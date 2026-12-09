import os
from copy import deepcopy
from dataclasses import asdict
from uuid import UUID, uuid4

from psycopg import sql

from commercepilot.retail.decision_models import CampaignRequest, Snapshot
from commercepilot.retail.fixtures import content_hash
from commercepilot.retail.knowledge import OFFLINE_MODEL
from commercepilot.retail.metrics import AnalysisScope, sku_metrics_params
from commercepilot.retail.research_contracts import ROLES
from commercepilot.retail.specialist import SPECIALIST_VERSION, role_skill
from commercepilot.retail.workflow_storage import MAX_REPORT_BYTES, bounded_json

REPORT_VERSION = "retail-reports-v1-mcp-1.30.0"


def research_inputs(
    conn, snapshot: Snapshot, request: CampaignRequest, owner: str
) -> tuple[dict, str]:
    domain_inputs = {
        "business": [{"sku": p.sku, "units": p.completed_units} for p in snapshot.products],
        "market": [
            {
                "sku": p.sku,
                "list_price_cents": p.list_price_cents,
                "quote": asdict(p.quote) if p.quote else None,
            }
            for p in snapshot.products
        ],
        "supply": [
            {
                "sku": p.sku,
                "inventory_date": p.inventory_date,
                "available_qty": p.available_qty,
                "safety_qty": p.safety_qty,
                "key_sku": p.key_sku,
            }
            for p in snapshot.products
        ],
    }
    meta = conn.execute(
        """
        SELECT component_versions FROM business.business_snapshots WHERE snapshot_id = %s
        """,
        (snapshot.snapshot_id,),
    ).fetchone()["component_versions"]
    common = (REPORT_VERSION, snapshot.as_of, sorted(request.categories))
    dependencies = {
        "business": (*common, request.lookback_days, meta["catalog"]),
        "market": (*common, meta["market"], meta["catalog"]),
        "supply": (*common, meta["inventory"], meta["catalog"]),
    }
    reports = {
        domain: (
            content_hash((dependencies[domain], facts)),
            {"facts": facts, "as_of": snapshot.as_of},
        )
        for domain, facts in domain_inputs.items()
    }
    documents = conn.execute(
        """
        SELECT doc_id, version, checksum FROM business.knowledge_documents
        WHERE snapshot_id = %s AND domain = 'marketing' AND effective_at <= %s
        ORDER BY doc_id, version
        """,
        (snapshot.snapshot_id, snapshot.as_of),
    ).fetchall()
    history = conn.execute(
        """
        SELECT h.campaign_id, h.sku, h.start_at, h.end_at, h.discount_cents,
               h.cap_qty, h.redeemed_qty, h.observed_sales
        FROM business.promotion_history h JOIN business.products p USING (snapshot_id, sku)
        WHERE h.snapshot_id = %s AND h.end_at <= %s + 1 AND p.category = ANY(%s)
        ORDER BY h.end_at DESC, h.campaign_id LIMIT 8
        """,
        (snapshot.snapshot_id, snapshot.as_of, list(request.categories)),
    ).fetchall()
    embedding_version = (
        os.getenv("COMMERCEPILOT_EMBEDDING_MODEL") or OFFLINE_MODEL,
        os.getenv("COMMERCEPILOT_EMBEDDING_MIN_SCORE"),
    )
    authorized_index = conn.execute(
        """
        SELECT c.doc_id, c.version, c.chunk_index, c.checksum, c.owner_id
        FROM app.knowledge_chunks c
        JOIN business.knowledge_documents d USING (snapshot_id, doc_id, version)
        WHERE c.snapshot_id = %s AND c.embedding_model = %s AND d.domain = 'marketing'
          AND d.effective_at <= %s AND (c.owner_id IS NULL OR c.owner_id = %s)
        ORDER BY c.doc_id, c.version, c.chunk_index
        """,
        (snapshot.snapshot_id, embedding_version[0], snapshot.as_of, owner),
    ).fetchall()
    return reports, content_hash(
        (
            common,
            asdict(snapshot.policy) if snapshot.policy else None,
            documents,
            authorized_index,
            history,
            embedding_version,
        )
    )


def specialist_fingerprints(conn, snapshot_id: str, request: CampaignRequest, owner: str) -> dict:
    """Fingerprint the read surfaces, including historical comparison and optional retrieval."""
    categories = list(request.categories)
    args = (snapshot_id, categories)

    # 哈希比较的是可见事实。排除行内的快照 ID 后，同一会话可把未变化的证据关联到新快照。
    def rows(table: str, sku_column: str = "sku"):
        query = sql.SQL(
            """
            SELECT to_jsonb(t) - 'snapshot_id' AS fact FROM business.{} t
            JOIN business.products p ON p.snapshot_id = t.snapshot_id AND p.sku = t.{}
            WHERE t.snapshot_id = %s AND p.active AND p.category = ANY(%s)
            ORDER BY fact
            """
        ).format(sql.Identifier(table), sql.Identifier(sku_column))
        return conn.execute(query, args).fetchall()

    catalog = rows("products")
    window = sku_metrics_params(
        AnalysisScope(days=request.lookback_days), snapshot_id, request.as_of
    )
    sales = conn.execute(
        """
        SELECT i.sku, (o.completed_at AT TIME ZONE 'Asia/Shanghai')::date AS day,
               sum(i.quantity) AS units,
               sum(i.quantity::bigint * i.paid_unit_cents) AS revenue,
               sum(i.quantity::bigint * i.cost_unit_cents) AS cost
        FROM business.orders o
        JOIN business.order_items i USING (snapshot_id, order_id)
        WHERE o.snapshot_id = %s AND o.status = 'completed' AND i.sku = ANY(%s)
          AND o.completed_at >= %s AND o.completed_at < %s
        GROUP BY i.sku, day ORDER BY i.sku, day
        """,
        (
            snapshot_id,
            [row["fact"]["sku"] for row in catalog],
            window["previous_start_at"],
            window["end_at"],
        ),
    ).fetchall()
    inputs = {
        "business": (sales, rows("traffic_daily")),
        "market": rows("competitor_prices", "matched_sku"),
        "supply": (sales, rows("inventory_snapshots"), rows("purchase_orders")),
    }
    embedding = os.getenv("COMMERCEPILOT_EMBEDDING_MODEL") or OFFLINE_MODEL
    index = conn.execute(
        """
        SELECT d.domain, c.doc_id, c.version, c.chunk_index, c.checksum, c.owner_id
        FROM app.knowledge_chunks c
        JOIN business.knowledge_documents d USING (snapshot_id, doc_id, version)
        WHERE c.snapshot_id = %s AND c.embedding_model = %s AND d.effective_at <= %s
          AND (c.owner_id IS NULL OR c.owner_id = %s)
        ORDER BY d.domain, c.doc_id, c.version, c.chunk_index
        """,
        (snapshot_id, embedding, request.as_of, owner),
    ).fetchall()
    common = (
        SPECIALIST_VERSION,
        REPORT_VERSION,
        os.getenv("COMMERCEPILOT_MODEL") or "demo",
        os.getenv("COMMERCEPILOT_MODEL_BASE_URL"),
        embedding,
        os.getenv("COMMERCEPILOT_EMBEDDING_BASE_URL"),
        os.getenv("COMMERCEPILOT_EMBEDDING_MIN_SCORE"),
        request.as_of,
        request.lookback_days,
        categories,
        owner,
        catalog,
    )
    return {
        role.domain: content_hash(
            (
                common,
                role_skill(role),
                inputs[role.domain],
                [r for r in index if r["domain"] == role.domain],
            )
        )
        for role in ROLES
    }


def prepare_specialist_report(cached: dict, snapshot_id: str, version: int) -> dict:
    payload = deepcopy(cached["payload"])
    if cached["snapshot_id"] != snapshot_id:
        payload["source_report_id"] = payload["report_id"]
        payload["report_id"] = str(uuid4())
        payload["snapshot_id"] = snapshot_id
        payload["task_scope"]["snapshot_id"] = snapshot_id
        payload["requirements_version"] = version
    return payload


def find_report(
    conn, thread_id, snapshot_id: str, domain: str, fingerprint: str, *, completed: bool = False
):
    return conn.execute(
        """
        SELECT report_id, snapshot_id, payload FROM app.workflow_reports
        WHERE thread_id = %s AND domain = %s AND dependency_hash = %s
          AND created_at >= now() - INTERVAL '1 day'
          AND (NOT %s OR payload->>'status' = 'ok')
        ORDER BY (snapshot_id = %s) DESC, created_at DESC LIMIT 1
        """,
        (thread_id, domain, fingerprint, completed, snapshot_id),
    ).fetchone()


def rebind_research(cached: dict, snapshot_id: str) -> dict:
    payload = deepcopy(cached["payload"])
    history = payload.get("historical_promotions")
    if history and history["snapshot_id"] != snapshot_id:
        history["origin_snapshot_id"] = history["snapshot_id"]
        history["snapshot_id"] = snapshot_id
    return payload


def report_ref(
    conn,
    thread_id,
    snapshot_id: str,
    domain: str,
    fingerprint: str,
    payload: dict,
    cached,
    *,
    specialist: bool = False,
):
    if cached and cached["snapshot_id"] == snapshot_id:
        return {
            "report_id": str(cached["report_id"]),
            "domain": domain,
            "action": "reused",
            "snapshot_id": snapshot_id,
        }
    report_id = UUID(payload["report_id"]) if specialist else uuid4()
    origin = cached["report_id"] if cached else None
    if cached and not specialist:
        payload = rebind_research(cached, snapshot_id)
    document, _ = bounded_json(payload, MAX_REPORT_BYTES)
    conn.execute(
        """
        INSERT INTO app.workflow_reports
        (report_id, thread_id, domain, snapshot_id, dependency_hash, rebound_from, payload)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (report_id, thread_id, domain, snapshot_id, fingerprint, origin, document),
    )
    return {
        "report_id": str(report_id),
        "domain": domain,
        "snapshot_id": snapshot_id,
        "action": "rebound" if origin else "computed",
        "rebound_from": str(origin) if origin else None,
    }

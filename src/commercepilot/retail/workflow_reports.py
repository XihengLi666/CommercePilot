import os
from copy import deepcopy
from dataclasses import asdict
from uuid import uuid4

from commercepilot.retail.decision_models import CampaignRequest, Snapshot
from commercepilot.retail.fixtures import content_hash
from commercepilot.retail.knowledge import OFFLINE_MODEL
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


def find_report(conn, thread_id, snapshot_id: str, domain: str, fingerprint: str):
    return conn.execute(
        """
        SELECT report_id, snapshot_id, payload FROM app.workflow_reports
        WHERE thread_id = %s AND domain = %s AND dependency_hash = %s
          AND created_at >= now() - INTERVAL '1 day'
        ORDER BY (snapshot_id = %s) DESC, created_at DESC LIMIT 1
        """,
        (thread_id, domain, fingerprint, snapshot_id),
    ).fetchone()


def rebind_research(cached: dict, snapshot_id: str) -> dict:
    payload = deepcopy(cached["payload"])
    history = payload.get("historical_promotions")
    if history and history["snapshot_id"] != snapshot_id:
        history["origin_snapshot_id"] = history["snapshot_id"]
        history["snapshot_id"] = snapshot_id
    return payload


def report_ref(
    conn, thread_id, snapshot_id: str, domain: str, fingerprint: str, payload: dict, cached
):
    if cached and cached["snapshot_id"] == snapshot_id:
        return {
            "report_id": str(cached["report_id"]),
            "domain": domain,
            "action": "reused",
            "snapshot_id": snapshot_id,
        }
    report_id = uuid4()
    origin = cached["report_id"] if cached else None
    if cached:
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

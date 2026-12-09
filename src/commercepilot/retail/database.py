import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from commercepilot.retail.fixtures import (
    AS_OF,
    COMPONENT_VERSIONS,
    SEED,
    SNAPSHOT_ID,
    TABLE_COLUMNS,
    VERSION,
    build_fixture,
    content_hash,
)

APP_DSN = "dbname=commercepilot_retail user=commercepilot_retail_app"
ADMIN_DSN = "dbname=commercepilot_retail"
MIGRATION_ROOT = Path("migrations/retail")
INVENTORY_REVISION_ID = f"{SNAPSHOT_ID}-inventory-v2"
SNAPSHOT_LOCK = 2026120940
logger = logging.getLogger(__name__)


def app_dsn() -> str:
    return os.getenv("COMMERCEPILOT_RETAIL_DSN") or APP_DSN


def admin_dsn() -> str:
    return os.getenv("COMMERCEPILOT_RETAIL_ADMIN_DSN") or ADMIN_DSN


def connect(dsn: str):
    return psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row)


def migrate(dsn: str) -> dict:
    with connect(dsn) as conn:
        existing = conn.execute(
            "SELECT to_regclass('public.catalog_product') IS NOT NULL AS legacy"
        ).fetchone()
        if existing["legacy"]:
            raise ValueError("旧采购数据库已被隔离，请为新版选择独立数据库。")
        migrations = sorted(MIGRATION_ROOT.glob("[0-9]*.sql"))
        if not migrations:
            raise FileNotFoundError(f"找不到零售数据库迁移：{MIGRATION_ROOT}")
        for migration in migrations:
            conn.execute(migration.read_text(encoding="utf-8"))
        health = database_health(conn)
    setup_workflow_storage(dsn)
    return health


def workflow_connection(dsn: str):
    return psycopg.connect(
        dsn,
        connect_timeout=5,
        row_factory=dict_row,
        autocommit=True,
        options="-c search_path=app,public",
    )


def setup_workflow_storage(dsn: str) -> None:
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.store.postgres import PostgresStore

    with workflow_connection(dsn) as conn:
        PostgresSaver(conn).setup()
        PostgresStore(conn).setup()
        conn.execute(
            """
            GRANT SELECT, INSERT, UPDATE, DELETE ON app.checkpoints, app.checkpoint_blobs,
                app.checkpoint_writes, app.store TO commercepilot_retail_app
            """
        )


def database_health(conn) -> dict:
    return conn.execute(
        """
        SELECT current_database() AS database,
               current_setting('server_version') AS postgresql,
               (SELECT extversion FROM pg_extension WHERE extname = 'vector') AS pgvector
        """
    ).fetchone()


def seed(
    dsn: str,
    directory: Path = Path("fixtures/retail"),
    *,
    inventory_revision: bool = False,
) -> dict:
    tables = build_fixture(directory)
    snapshot_id = INVENTORY_REVISION_ID if inventory_revision else SNAPSHOT_ID
    versions = {**COMPONENT_VERSIONS, "inventory": 2} if inventory_revision else COMPONENT_VERSIONS
    if inventory_revision:
        tables["inventory_snapshots"] = [
            ("LAP-A", AS_OF, 30, 3, 2) if row[:2] == ("LAP-A", AS_OF) else row
            for row in tables["inventory_snapshots"]
        ]
    checksum = content_hash(
        {
            "snapshot_id": snapshot_id,
            "component_versions": versions,
            "seed": SEED,
            "tables": tables,
        }
    )
    with connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s::bigint)", (SNAPSHOT_LOCK,))
        result = conn.execute(
            """
            INSERT INTO business.business_snapshots
                (snapshot_id, as_of, fixture_version, component_versions, seed, checksum, synthetic)
            VALUES (%s, %s, %s, %s, %s, %s, true)
            ON CONFLICT (snapshot_id) DO NOTHING RETURNING snapshot_id
            """,
            (snapshot_id, AS_OF, VERSION, Jsonb(versions), SEED, checksum),
        ).fetchone()
        # 同一快照 ID 对应同一份输入。重复导入时核对内容哈希，发现变化就要求更新快照版本。
        if result is None:
            current = conn.execute(
                "SELECT checksum FROM business.business_snapshots WHERE snapshot_id = %s",
                (snapshot_id,),
            ).fetchone()
            if current["checksum"] != checksum:
                raise ValueError("同一快照 ID 的内容有变化，请升级 fixture 版本后再导入。")
        else:
            for name, columns in TABLE_COLUMNS.items():
                command = sql.SQL("COPY {} ({}) FROM STDIN").format(
                    sql.Identifier("business", name),
                    sql.SQL(", ").join(map(sql.Identifier, ["snapshot_id", *columns.split()])),
                )
                with conn.cursor().copy(command) as copy:
                    for row in tables[name]:
                        copy.write_row(
                            (snapshot_id, *(Jsonb(v) if isinstance(v, dict) else v for v in row))
                        )
        if inventory_revision:
            conn.execute(
                """
                INSERT INTO app.knowledge_chunks
                SELECT %s, doc_id, version, chunk_index, embedding_model, body,
                       checksum, lexemes, embedding, owner_id
                FROM app.knowledge_chunks WHERE snapshot_id = %s
                ON CONFLICT DO NOTHING
                """,
                (snapshot_id, SNAPSHOT_ID),
            )
    return {"snapshot_id": snapshot_id, "checksum": checksum, "inserted": result is not None}


def latest_snapshot(conn) -> dict:
    row = conn.execute(
        """
        SELECT * FROM business.business_snapshots WHERE synthetic
        ORDER BY as_of DESC, (component_versions->>'inventory')::int DESC, snapshot_id DESC LIMIT 1
        """
    ).fetchone()
    if row is None:
        raise LookupError("找不到经营快照，请先导入样本。")
    return row


def read_snapshot(conn, snapshot_id: str) -> dict:
    row = conn.execute(
        "SELECT * FROM business.business_snapshots WHERE snapshot_id = %s",
        (snapshot_id,),
    ).fetchone()
    if row is None:
        raise LookupError("找不到指定经营快照，请先导入样本。")
    return row


def health(dsn: str) -> dict:
    with connect(dsn) as conn:
        data = database_health(conn)
        fixture = read_snapshot(conn, SNAPSHOT_ID)
    if not data["pgvector"]:
        raise LookupError("还未启用 pgvector，请运行迁移。")
    return {"status": "ok", **data, "snapshot_id": fixture["snapshot_id"]}


def snapshot(dsn: str, snapshot_id: str = SNAPSHOT_ID) -> dict:
    started = datetime.now(UTC)
    with connect(dsn) as conn:
        details = read_snapshot(conn, snapshot_id)
        categories = conn.execute(
            """
            SELECT category, count(*) AS sku_count FROM business.products
            WHERE snapshot_id = %s GROUP BY category ORDER BY category
            """,
            (snapshot_id,),
        ).fetchall()
        counts = {}
        for table in TABLE_COLUMNS:
            query = sql.SQL("SELECT count(*) AS count FROM {} WHERE snapshot_id = %s").format(
                sql.Identifier("business", table)
            )
            counts[table] = conn.execute(query, (snapshot_id,)).fetchone()["count"]
    return {
        **details,
        "categories": categories,
        "counts": counts,
        **record_run(dsn, "retail.snapshot", started, details),
    }


def record_run(
    dsn: str,
    component: str,
    started: datetime,
    snapshot: dict,
    events: tuple[tuple[str, dict], ...] = (),
    *,
    status: str = "ok",
    context: dict | None = None,
) -> dict:
    run_id = uuid4()
    ended = datetime.now(UTC)
    trace_status = "recorded"
    metadata = {key: snapshot[key] for key in ("snapshot_id", "fixture_version")}
    context = context or {}
    all_events = [("run.started", started, {})]
    all_events += [(name, ended, payload) for name, payload in events]
    all_events.append(("run.completed", ended, {"status": status}))
    try:
        with connect(dsn) as conn:
            conn.execute(
                """
                INSERT INTO observability.runs
                    (run_id, component, started_at, ended_at, status, snapshot_id, fixture_version,
                     principal_id, thread_id, agent_variant, model_id, config_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    component,
                    started,
                    ended,
                    status,
                    metadata["snapshot_id"],
                    metadata["fixture_version"],
                    *(context.get(key) for key in (
                        "principal_id", "thread_id", "agent_variant", "model_id", "config_hash"
                    )),
                ),
            )
            for event, recorded, payload in all_events:
                conn.execute(
                    """
                    INSERT INTO observability.run_events
                        (event_id, run_id, event_type, recorded_at, payload)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (uuid4(), run_id, event, recorded, Jsonb({**metadata, **payload})),
                )
    except psycopg.Error as exc:
        logger.warning("Run %s has no trace (%s)", run_id, exc.sqlstate or type(exc).__name__)
        trace_status = "unavailable"
    return {"run_id": run_id, "trace_status": trace_status}

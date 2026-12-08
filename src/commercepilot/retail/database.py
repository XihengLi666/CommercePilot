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
        return database_health(conn)


def database_health(conn) -> dict:
    return conn.execute(
        """
        SELECT current_database() AS database,
               current_setting('server_version') AS postgresql,
               (SELECT extversion FROM pg_extension WHERE extname = 'vector') AS pgvector
        """
    ).fetchone()


def seed(dsn: str, directory: Path = Path("fixtures/retail")) -> dict:
    tables = build_fixture(directory)
    checksum = content_hash(
        {
            "snapshot_id": SNAPSHOT_ID,
            "component_versions": COMPONENT_VERSIONS,
            "seed": SEED,
            "tables": tables,
        }
    )
    with connect(dsn) as conn:
        result = conn.execute(
            """
            INSERT INTO business.business_snapshots
                (snapshot_id, as_of, fixture_version, component_versions, seed, checksum, synthetic)
            VALUES (%s, %s, %s, %s, %s, %s, true)
            ON CONFLICT (snapshot_id) DO NOTHING RETURNING snapshot_id
            """,
            (SNAPSHOT_ID, AS_OF, VERSION, Jsonb(COMPONENT_VERSIONS), SEED, checksum),
        ).fetchone()
        if result is None:
            current = conn.execute(
                "SELECT checksum FROM business.business_snapshots WHERE snapshot_id = %s",
                (SNAPSHOT_ID,),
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
                            (SNAPSHOT_ID, *(Jsonb(v) if isinstance(v, dict) else v for v in row))
                        )
    return {"snapshot_id": SNAPSHOT_ID, "checksum": checksum, "inserted": result is not None}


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
) -> dict:
    run_id = uuid4()
    ended = datetime.now(UTC)
    trace_status = "recorded"
    metadata = {key: snapshot[key] for key in ("snapshot_id", "fixture_version")}
    all_events = [("run.started", started, {})]
    all_events += [(name, ended, payload) for name, payload in events]
    all_events.append(("run.completed", ended, {}))
    try:
        with connect(dsn) as conn:
            conn.execute(
                """
                INSERT INTO observability.runs
                    (run_id, component, started_at, ended_at, status, snapshot_id, fixture_version)
                VALUES (%s, %s, %s, %s, 'ok', %s, %s)
                """,
                (
                    run_id,
                    component,
                    started,
                    ended,
                    metadata["snapshot_id"],
                    metadata["fixture_version"],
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

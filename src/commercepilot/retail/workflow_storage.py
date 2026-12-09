import json
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from langgraph.store.postgres import PostgresStore
from psycopg.types.json import Jsonb

from commercepilot.retail.database import workflow_connection
from commercepilot.retail.workflow_models import PreferencesPatch, WorkflowConflict

MAX_ARTIFACT_BYTES = 4 * 1024 * 1024
MAX_REPORT_BYTES = 128 * 1024


def _token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def create_session(dsn: str) -> dict:
    owner, token = uuid4(), token_urlsafe(32)
    with workflow_connection(dsn) as conn:
        conn.execute(
            "INSERT INTO app.local_sessions (owner_id, token_hash) VALUES (%s, %s)",
            (owner, _token_hash(token)),
        )
    return {"owner_id": owner, "token": token}


def authenticate(dsn: str, token: str) -> UUID:
    if not 32 <= len(token) <= 128:
        raise PermissionError("需要有效的本地会话令牌。")
    with workflow_connection(dsn) as conn:
        row = conn.execute(
            "SELECT owner_id FROM app.local_sessions WHERE token_hash = %s",
            (_token_hash(token),),
        ).fetchone()
    if row is None:
        raise PermissionError("需要有效的本地会话令牌。")
    return row["owner_id"]


def create_thread(dsn: str, owner: UUID) -> dict:
    thread_id = uuid4()
    with workflow_connection(dsn) as conn:
        conn.execute(
            "INSERT INTO app.operation_threads (thread_id, owner_id) VALUES (%s, %s)",
            (thread_id, owner),
        )
    return {"thread_id": thread_id, "requirements_version": 0}


def get_thread(conn, owner: UUID, thread_id: UUID) -> dict:
    row = conn.execute(
        "SELECT * FROM app.operation_threads WHERE thread_id = %s AND owner_id = %s",
        (thread_id, owner),
    ).fetchone()
    if row is None:
        raise LookupError("找不到当前会话的任务。")
    return row


@contextmanager
def locked_thread(dsn: str, owner: UUID, thread_id: UUID):
    with workflow_connection(dsn) as conn:
        get_thread(conn, owner, thread_id)
        lock = conn.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 40)) AS locked",
            (str(thread_id),),
        ).fetchone()
        if not lock["locked"]:
            raise WorkflowConflict("任务正在处理，请稍后重试。")
        yield conn


def get_run(conn, owner: UUID, run_id: UUID) -> dict:
    row = conn.execute(
        """
        SELECT r.* FROM app.workflow_runs r JOIN app.operation_threads t USING (thread_id)
        WHERE r.run_id = %s AND t.owner_id = %s
        """,
        (run_id, owner),
    ).fetchone()
    if row is None:
        raise LookupError("找不到当前会话的运行记录。")
    return row


def list_runs(conn, owner: UUID, limit: int, offset: int) -> list[dict]:
    return conn.execute(
        """
        SELECT r.run_id, r.thread_id, r.created_at,
               r.response->>'status' AS status, r.response->>'trace_id' AS trace_id,
               r.response->>'agent_variant' AS agent_variant
        FROM app.workflow_runs r JOIN app.operation_threads t USING (thread_id)
        WHERE t.owner_id = %s ORDER BY r.created_at DESC,r.run_id LIMIT %s OFFSET %s
        """, (owner, limit, offset),
    ).fetchall()


def save_feedback(conn, owner: UUID, run_id: UUID, rating: int, note: str) -> dict:
    get_run(conn, owner, run_id)
    feedback_id = uuid4()
    conn.execute(
        "INSERT INTO app.run_feedback (feedback_id,run_id,rating,note) VALUES (%s,%s,%s,%s)",
        (feedback_id, run_id, rating, note),
    )
    return {"feedback_id": feedback_id, "run_id": run_id, "rating": rating}


def get_artifact(conn, owner: UUID, run_id: UUID) -> dict | None:
    get_run(conn, owner, run_id)
    row = conn.execute(
        "SELECT payload FROM app.workflow_artifacts WHERE artifact_id = %s",
        (run_id,),
    ).fetchone()
    return row["payload"] if row else None


def bounded_json(value: dict, limit: int) -> tuple[Jsonb, int]:
    data = jsonable_encoder(value)
    size = len(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode())
    if size > limit:
        raise ValueError("工作流产物超出存储上限。")
    return Jsonb(data), size


def preferences(dsn: str, owner: UUID, patch: PreferencesPatch | None = None, delete=None) -> dict:
    namespace = (str(owner), "preferences")
    with workflow_connection(dsn) as conn:
        store = PostgresStore(conn)
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 41))", (str(owner),))
            if patch:
                changes = patch.model_dump(exclude_unset=True, exclude={"source_message_id"})
                for key, value in changes.items():
                    if value is not None:
                        store.put(
                            namespace,
                            key,
                            {
                                "key": key,
                                "value": value,
                                "source_message_id": str(patch.source_message_id),
                                "updated_at": datetime.now(UTC).isoformat(),
                                "status": "active",
                            },
                        )
                    else:
                        store.delete(namespace, key)
            if delete:
                store.delete(namespace, delete)
            return {item.key: item.value for item in store.search(namespace)}

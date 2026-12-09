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
        "SELECT * FROM app.operation_threads "
        "WHERE thread_id = %s AND owner_id = %s AND deleted_at IS NULL",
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
        get_thread(conn, owner, thread_id)
        yield conn


THREAD_SUMMARY = """
    SELECT t.thread_id, t.created_at, first_run.title,
           COALESCE(totals.last_activity, t.created_at) AS last_activity,
           jsonb_build_object(
               'input_tokens', totals.input_tokens,
               'output_tokens', totals.output_tokens,
               'total_tokens', totals.total_tokens,
               'unreported_calls', totals.unreported_calls
           ) AS usage
    FROM app.operation_threads t
    LEFT JOIN LATERAL (
        SELECT left(response->>'question', 48) AS title
        FROM app.workflow_runs WHERE thread_id = t.thread_id AND response->>'question' IS NOT NULL
        ORDER BY created_at, run_id LIMIT 1
    ) first_run ON true
    CROSS JOIN LATERAL (
        SELECT max(asked_at) AS last_activity,
               COALESCE(sum((usage->>'input_tokens')::bigint), 0)::bigint AS input_tokens,
               COALESCE(sum((usage->>'output_tokens')::bigint), 0)::bigint AS output_tokens,
               COALESCE(sum((usage->>'total_tokens')::bigint), 0)::bigint AS total_tokens,
               COALESCE(sum((usage->>'unreported_calls')::bigint), 0)::bigint AS unreported_calls
        FROM (
            SELECT COALESCE((response->>'asked_at')::timestamptz, created_at) AS asked_at,
                   COALESCE(NULLIF(response->'turn_usage', 'null'::jsonb),
                                        response->'model_usage') AS usage
            FROM app.workflow_runs WHERE thread_id = t.thread_id
        ) run_usage
    ) totals
    WHERE t.owner_id = %(owner)s AND t.deleted_at IS NULL
"""


def list_threads(conn, owner: UUID, limit: int, offset: int) -> list[dict]:
    return conn.execute(
        THREAD_SUMMARY
        + " ORDER BY last_activity DESC, t.thread_id LIMIT %(limit)s OFFSET %(offset)s",
        dict(owner=owner, limit=limit, offset=offset),
    ).fetchall()


def thread_history(conn, owner: UUID, thread_id: UUID, limit: int, offset: int) -> dict:
    thread = conn.execute(
        THREAD_SUMMARY + " AND t.thread_id = %(thread_id)s",
        dict(owner=owner, thread_id=thread_id),
    ).fetchone()
    if thread is None:
        raise LookupError("找不到当前会话的任务。")
    rows = conn.execute(
        """
        SELECT r.response, r.created_at FROM app.workflow_runs r
        JOIN app.operation_threads t USING (thread_id)
        WHERE r.thread_id = %s AND t.owner_id = %s AND t.deleted_at IS NULL
        ORDER BY r.created_at DESC, r.run_id DESC LIMIT %s OFFSET %s
        """,
        (thread_id, owner, limit + 1, offset),
    ).fetchall()
    turns = [
        {**row["response"], "asked_at": row["response"].get("asked_at") or row["created_at"]}
        for row in reversed(rows[:limit])
    ]
    return {**thread, "turns": turns, "has_older": len(rows) > limit}


def delete_thread(dsn: str, owner: UUID, thread_id: UUID) -> dict:
    with locked_thread(dsn, owner, thread_id) as conn, conn.transaction():
        conn.execute(
            "UPDATE app.operation_threads SET deleted_at = now() WHERE thread_id = %s",
            (thread_id,),
        )
        conn.execute(
            "UPDATE app.workflow_proposals SET status = 'invalidated', decided_at = now() "
            "WHERE thread_id = %s AND status = 'pending'",
            (thread_id,),
        )
    return {"thread_id": thread_id, "deleted": True}


def get_run(conn, owner: UUID, run_id: UUID) -> dict:
    row = conn.execute(
        """
        SELECT r.* FROM app.workflow_runs r JOIN app.operation_threads t USING (thread_id)
        WHERE r.run_id = %s AND t.owner_id = %s AND t.deleted_at IS NULL
        """,
        (run_id, owner),
    ).fetchone()
    if row is None:
        raise LookupError("找不到当前会话的运行记录。")
    return row


def list_runs(conn, owner: UUID, limit: int, offset: int, *,
              status: str | None = None, model: str | None = None,
              agent_variant: str | None = None) -> list[dict]:
    return conn.execute(
        """
        SELECT r.run_id, r.thread_id, r.created_at,
               r.response->>'question' AS question, r.response->>'status' AS status,
               r.response->>'trace_id' AS trace_id, r.response->>'model' AS model,
               r.response->>'agent_variant' AS agent_variant, r.response->>'tool' AS tool
        FROM app.workflow_runs r JOIN app.operation_threads t USING (thread_id)
        WHERE t.owner_id = %(owner)s AND t.deleted_at IS NULL
          AND (%(status)s::text IS NULL OR r.response->>'status' = %(status)s)
          AND (%(model)s::text IS NULL OR r.response->>'model' = %(model)s)
          AND (%(agent)s::text IS NULL OR r.response->>'agent_variant' = %(agent)s)
        ORDER BY r.created_at DESC, r.run_id LIMIT %(limit)s OFFSET %(offset)s
        """, dict(owner=owner, status=status, model=model, agent=agent_variant,
                  limit=limit, offset=offset),
    ).fetchall()


def save_workbench_run(dsn: str, owner: UUID, question: str, model: str, variant: str,
                       snapshot_id: str | None, reply: dict) -> UUID:
    run_id, thread_id = uuid4(), uuid4()
    data = reply.get("data") or {}
    response = {
        "run_id": run_id, "thread_id": thread_id, "question": question, "model": model,
        "agent_variant": variant, "snapshot_id": data.get("snapshot_id") or snapshot_id,
        "status": reply.get("status", "error"), "message": reply.get("message"),
        "error_type": reply.get("error_type"), "tool": reply.get("tool"),
        "trace_id": reply.get("trace_id") or (
            data.get("run_id") if data.get("trace_status") == "recorded" else None
        ),
        "tool_spans": data.get("tool_spans", []), "model_usage": reply.get("model_usage"),
        "report_refs": [], "specialist_reports": data.get("specialist_reports"),
        "facts": data.get("totals"),
    }
    with workflow_connection(dsn) as conn, conn.transaction():
        # Quick questions retain independent execution, with one owned run per question.
        conn.execute(
            "INSERT INTO app.operation_threads (thread_id, owner_id) VALUES (%s, %s)",
            (thread_id, owner),
        )
        conn.execute(
            "INSERT INTO app.workflow_runs (run_id, thread_id, request_hash, response) "
            "VALUES (%s, %s, %s, %s)",
            (run_id, thread_id, sha256(question.encode()).hexdigest(),
             Jsonb(jsonable_encoder(response))),
        )
    return run_id


def list_feedback(conn, owner: UUID, run_id: UUID) -> list[dict]:
    get_run(conn, owner, run_id)
    return conn.execute(
        "SELECT feedback_id, rating, note, created_at FROM app.run_feedback "
        "WHERE run_id=%s ORDER BY created_at DESC, feedback_id LIMIT 100", (run_id,),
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

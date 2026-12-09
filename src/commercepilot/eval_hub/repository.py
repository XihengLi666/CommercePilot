from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from commercepilot.retail.database import connect

FAILED = frozenset({"failed", "error", "timeout", "evaluator_error"})
CATEGORIES = (
    "routing",
    "sql",
    "retrieval",
    "memory",
    "tool",
    "planning",
    "collaboration",
    "constraint",
    "timeout",
    "security",
    "forecast_assumption",
    "optimization",
    "snapshot_consistency",
    "strategy_conflict",
    "other",
)
TRANSITIONS = {
    "new": {"reviewed", "rejected"},
    "reviewed": {"regression_added", "rejected"},
    "regression_added": {"fixed"},
    "fixed": {"verified"},
}


def report_bad_case(
    dsn: str,
    category: str,
    description: str,
    *,
    run_id: UUID | None = None,
    result_id: UUID | None = None,
) -> dict:
    if category not in CATEGORIES or not 1 <= len(description.strip()) <= 500:
        raise ValueError("请选择失败分类并提供简短的脱敏描述")
    if (run_id is None) == (result_id is None):
        raise ValueError("请指定一个业务运行或一个失败评测结果")
    with connect(dsn) as conn:
        if (
            run_id
            and not conn.execute(
                "SELECT 1 FROM app.workflow_runs WHERE run_id=%s",
                (run_id,),
            ).fetchone()
        ):
            raise LookupError("找不到业务运行")
        if result_id:
            row = conn.execute(
                "SELECT status FROM evaluation.eval_case_results WHERE result_id=%s",
                (result_id,),
            ).fetchone()
            if not row or row["status"] not in FAILED:
                raise ValueError("必须从实际失败的结果创建 Bad Case")
        return conn.execute(
            """
            INSERT INTO evaluation.bad_cases
              (bad_case_id,run_id,failed_result_id,category,description)
            VALUES (%s,%s,%s,%s,%s) RETURNING *
            """,
            (uuid4(), run_id, result_id, category, description.strip()),
        ).fetchone()


def update_bad_case(
    dsn: str,
    bad_case_id: UUID,
    status: str,
    *,
    reviewer: str | None = None,
    root_cause: str | None = None,
    case_id: str | None = None,
    fix_commit: str | None = None,
    result_id: UUID | None = None,
) -> dict:
    with connect(dsn) as conn:
        row = conn.execute(
            "SELECT * FROM evaluation.bad_cases WHERE bad_case_id=%s FOR UPDATE",
            (bad_case_id,),
        ).fetchone()
        if not row:
            raise LookupError("找不到 Bad Case")
        if status not in TRANSITIONS.get(row["status"], set()):
            raise ValueError("无效的 Bad Case 状态流转")
        changes = {
            "reviewer": None,
            "root_cause": None,
            "regression_case_id": None,
            "fix_commit": None,
            "verified_result_id": None,
        }
        if status in {"reviewed", "rejected"}:
            if not reviewer or not root_cause or len(reviewer) > 80 or len(root_cause) > 500:
                raise ValueError("请记录审核人和原因")
            changes.update(reviewer=reviewer, root_cause=root_cause)
        if status == "regression_added":
            exists = conn.execute(
                """
                SELECT 1 FROM evaluation.dataset_versions
                WHERE split='regression' AND cases @> %s LIMIT 1
                """,
                (Jsonb([{"case_id": case_id}]),),
            ).fetchone()
            if not exists:
                raise ValueError("请先导入含该用例的 regression 数据集")
            changes["regression_case_id"] = case_id
        if status == "fixed":
            if (
                not fix_commit
                or len(fix_commit) != 40
                or any(ch not in "0123456789abcdef" for ch in fix_commit)
            ):
                raise ValueError("请提供完整的修复 Git SHA")
            changes["fix_commit"] = fix_commit
        if status == "verified":
            passed = conn.execute(
                """
                SELECT 1 FROM evaluation.eval_case_results c
                JOIN evaluation.eval_runs r USING (eval_run_id)
                WHERE c.result_id=%s AND c.case_id=%s AND c.status='passed'
                  AND r.split='regression' AND r.config->>'git_commit'=%s
                """,
                (result_id, row["regression_case_id"], row["fix_commit"]),
            ).fetchone()
            if not passed:
                raise ValueError("请提供修复提交上该回归用例的通过结果")
            changes["verified_result_id"] = result_id
        return conn.execute(
            """
            UPDATE evaluation.bad_cases SET status=%(status)s, updated_at=now(),
                reviewer=coalesce(%(reviewer)s,reviewer),
                root_cause=coalesce(%(root_cause)s,root_cause),
                regression_case_id=coalesce(%(regression_case_id)s,regression_case_id),
                fix_commit=coalesce(%(fix_commit)s,fix_commit),
                verified_result_id=coalesce(%(verified_result_id)s,verified_result_id)
            WHERE bad_case_id=%(id)s RETURNING *
            """,
            {**changes, "status": status, "id": bad_case_id},
        ).fetchone()


def list_bad_cases(dsn: str, limit: int, offset: int) -> list[dict]:
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("分页参数无效")
    with connect(dsn) as conn:
        return conn.execute(
            "SELECT * FROM evaluation.bad_cases ORDER BY created_at DESC,bad_case_id "
            "LIMIT %s OFFSET %s",
            (limit, offset),
        ).fetchall()


def read_report(dsn: str, run_id: UUID) -> dict:
    with connect(dsn) as conn:
        result = conn.execute(
            "SELECT * FROM evaluation.eval_runs WHERE eval_run_id=%s",
            (run_id,),
        ).fetchone()
        if not result:
            raise LookupError("找不到评测运行")
        trials = conn.execute(
            """
            SELECT result_id,case_id,trial,status,details FROM evaluation.eval_case_results
            WHERE eval_run_id=%s ORDER BY case_id,trial
            """,
            (run_id,),
        ).fetchall()
    return {
        **result,
        "trials": [
            {**{k: v for k, v in row.items() if k != "details"}, **row["details"]} for row in trials
        ],
    }


def read_trace(dsn: str, run_id: UUID, limit: int, offset: int) -> dict:
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError("分页参数无效")
    with connect(dsn) as conn:
        row = conn.execute(
            "SELECT * FROM observability.runs WHERE run_id=%s",
            (run_id,),
        ).fetchone()
        if not row:
            raise LookupError("找不到存储的 Trace")
        events = conn.execute(
            """
            SELECT event_id,event_type,recorded_at,span_id,parent_span_id,duration_ms,payload
            FROM observability.run_events WHERE run_id=%s
            ORDER BY recorded_at,event_id LIMIT %s OFFSET %s
            """,
            (run_id, limit, offset),
        ).fetchall()
    return {"run": row, "events": events}

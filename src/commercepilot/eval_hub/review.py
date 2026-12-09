from uuid import UUID

from commercepilot.eval_hub.repository import read_report, read_trace
from commercepilot.retail.database import connect


def check_review_connection(dsn: str) -> str:
    with connect(dsn) as conn:
        identity = conn.execute(
            "SELECT current_database() AS name, current_user AS role"
        ).fetchone()
    if (
        not identity["name"].startswith("commercepilot_eval_")
        or identity["role"] != "commercepilot_eval_review"
    ):
        raise ValueError("请配置独立评测库的 commercepilot_eval_review 只读连接。")
    return dsn


def review_overview(dsn: str) -> dict:
    with connect(dsn) as conn:
        datasets = conn.execute(
            "SELECT * FROM evaluation.review_datasets ORDER BY split, version DESC LIMIT 100"
        ).fetchall()
        runs = conn.execute(
            """
            SELECT eval_run_id, split, version, dataset_hash, started_at, status, summary,
                   config->>'agent_variant' AS agent_variant, config->>'model_id' AS model,
                   config->>'git_commit' AS git_commit
            FROM evaluation.eval_runs ORDER BY started_at DESC, eval_run_id LIMIT 100
            """
        ).fetchall()
        bad_cases = conn.execute(
            """
            SELECT b.bad_case_id, b.category, b.description, b.status, b.root_cause,
                   b.regression_case_id, b.fix_commit,
                   f.eval_run_id AS failed_eval_run_id, b.failed_result_id,
                   v.eval_run_id AS verified_eval_run_id, b.verified_result_id
            FROM evaluation.bad_cases b
            LEFT JOIN evaluation.eval_case_results f ON f.result_id=b.failed_result_id
            LEFT JOIN evaluation.eval_case_results v ON v.result_id=b.verified_result_id
            ORDER BY b.updated_at DESC, b.bad_case_id LIMIT 100
            """
        ).fetchall()
    return {"datasets": datasets, "runs": runs, "bad_cases": bad_cases}


def review_report(dsn: str, run_id: UUID) -> dict:
    report = read_report(dsn, run_id)
    with connect(dsn) as conn:
        inputs = conn.execute(
            """
            SELECT case_id, turns, retrieval_query FROM evaluation.review_case_inputs
            WHERE split=%s AND version=%s AND case_id=ANY(%s)
            """,
            (report["split"], report["version"], list({r["case_id"] for r in report["trials"]})),
        ).fetchall()
    return {**report, "inputs": {row["case_id"]: row for row in inputs}}


def review_trace(dsn: str, result_id: UUID, source: str, limit: int, offset: int) -> dict:
    key = {"workflow": "trace_id", "agent": "agent_trace_id"}[source]
    with connect(dsn) as conn:
        result = conn.execute(
            "SELECT details->>%s AS trace_id FROM evaluation.eval_case_results WHERE result_id=%s",
            (key, result_id),
        ).fetchone()
    if not result or not result["trace_id"]:
        raise LookupError("此评测试验没有相应的 Trace。")
    return read_trace(dsn, UUID(result["trace_id"]), limit, offset)

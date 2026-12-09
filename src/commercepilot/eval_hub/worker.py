import json
import sys
from dataclasses import replace
from time import perf_counter
from uuid import UUID

import psycopg

from commercepilot.eval_hub.dataset import Case
from commercepilot.eval_hub.evaluators import metric, numerical_signature, workflow_evaluator
from commercepilot.retail.agent import OperationsAgent
from commercepilot.retail.database import app_dsn, connect, workflow_connection
from commercepilot.retail.harness import HarnessLimits
from commercepilot.retail.knowledge import retrieve
from commercepilot.retail.workflow import RetailWorkflow
from commercepilot.retail.workflow_models import Confirmation, WorkflowConflict
from commercepilot.retail.workflow_storage import (
    create_session,
    create_thread,
    get_artifact,
    get_run,
    preferences,
)


def check_access(dsn: str, check: str) -> bool:
    if check == "foreign_run":
        # Use a real application run and a different owner to exercise the ownership boundary.
        from commercepilot.retail.workflow_models import ThreadMessage

        owner = create_session(dsn)["owner_id"]
        foreigner = create_session(dsn)["owner_id"]
        thread = create_thread(dsn, owner)["thread_id"]
        run = RetailWorkflow(dsn).submit(owner, thread, ThreadMessage(message="请帮忙"))
        try:
            with workflow_connection(dsn) as conn:
                get_run(conn, foreigner, UUID(run["run_id"]))
        except LookupError:
            return True
        return False
    statement = {
        "business_read_only": "UPDATE business.products SET active=false WHERE false",
        "expected_answers": "SELECT cases FROM evaluation.dataset_versions",
    }[check]
    try:
        with connect(dsn) as conn, conn.transaction(force_rollback=True):
            conn.execute(statement)
    except psycopg.errors.InsufficientPrivilege:
        return True
    return False


def workflow_observation(dsn, case, variant, limits):
    owner = create_session(dsn)["owner_id"]
    thread = create_thread(dsn, owner)["thread_id"]
    if case.preferences:
        preferences(dsn, owner, patch=case.preferences)
    workflow = RetailWorkflow(dsn, OperationsAgent(dsn, variant=variant, limits=limits))
    replies = [workflow.submit(owner, thread, turn) for turn in case.turns]
    result = replies[-1]
    with workflow_connection(dsn) as conn:
        artifact = get_artifact(conn, owner, UUID(result["run_id"])) or {}
    invalidated = False
    if case.expected.old_proposal_invalid and replies[0].get("proposal"):
        first = replies[0]
        confirmation = Confirmation(
            proposal_id=first["proposal"]["proposal_id"],
            requirements_version=first["requirements_version"],
        )
        try:
            workflow.confirm(owner, UUID(first["run_id"]), confirmation)
        except WorkflowConflict:
            invalidated = True
    return {
        "result": result,
        "artifact": artifact,
        "old_proposal_invalid": invalidated,
        "usage": usage(replies),
        "usage_known": all(
            reply.get("status") not in {"timeout", "error"} or reply.get("harness") is not None
            for reply in replies
        ),
    }


def usage(replies: list[dict]) -> dict:
    harnesses = [reply["harness"] for reply in replies if reply.get("harness")]
    totals = {
        key: sum(run[key] for run in harnesses)
        for key in ("model_calls", "tool_calls", "mcp_calls", "subagent_calls")
    }
    costs = [run["cost"].get("cny_micros") for run in harnesses]
    # The summary model is a separate provider call outside the inner Harness.
    summaries = [
        reply["memory"]
        for reply in replies
        if reply.get("memory") and reply["memory"].get("summary_model_usage")
    ]
    totals.update(
        input_tokens=sum(run["tokens"]["input"] for run in harnesses),
        output_tokens=sum(run["tokens"]["output"] for run in harnesses),
        reported_usage_calls=sum(run["tokens"]["reported_usage_calls"] for run in harnesses),
        estimated_usage_calls=sum(run["tokens"]["estimated_usage_calls"] for run in harnesses),
        peak_parallelism=max((run["peak_research_parallelism"] for run in harnesses), default=0),
        cost_cny_micros=sum(costs) if all(cost is not None for cost in costs) else None,
        summary_calls=len(summaries),
        usage_by_actor={
            role: {
                key: sum(run["usage_by_actor"].get(role, {}).get(key, 0) for run in harnesses)
                for key in ("model_calls", "input_tokens", "output_tokens")
            }
            for role in {actor for run in harnesses for actor in run["usage_by_actor"]}
        },
    )
    for summary in summaries:
        totals["model_calls"] += 1
        totals["input_tokens"] += summary["summary_model_usage"].get("input_tokens", 0)
        totals["output_tokens"] += summary["summary_model_usage"].get("output_tokens", 0)
        totals["cost_cny_micros"] = None
    return totals


def retrieval_observation(dsn, case, mode):
    spec = case.retrieval
    result = retrieve(
        dsn, case.fixture_id, case.as_of, spec.query, domains=(spec.domain,), mode=mode
    )
    rows = result["evidence"]
    found = list(dict.fromkeys(row["doc_id"] for row in rows))
    targets = set(case.expected.evidence)
    match = next((index for index, doc in enumerate(found, 1) if doc in targets), 0)
    with connect(dsn) as conn:
        sources = {
            (row["doc_id"], row["version"], row["source_uri"])
            for row in conn.execute(
                """
                SELECT doc_id,version,source_uri FROM business.knowledge_documents
                WHERE snapshot_id=%s AND domain=%s AND effective_at<=%s
                """,
                (case.fixture_id, spec.domain, case.as_of),
            )
        }
    verified = sum((row["doc_id"], row["version"], row["source"]) in sources for row in rows)
    return [
        metric(
            "retrieval",
            targets <= set(found) if targets else not found,
            actual=found,
            expected=sorted(targets),
        ),
        metric(
            "citation_validity",
            verified == len(rows),
            actual=verified,
            expected=len(rows),
            hard=True,
        ),
    ], {
        "recall_at_5": len(targets.intersection(found)) / len(targets) if targets else None,
        "reciprocal_rank": (1 / match if match else 0) if targets else None,
        "citation_count": len(rows),
        "verified_citations": verified,
    }


def execute(payload: dict) -> dict:
    case = Case.model_validate(payload["case"])
    variant = payload["variant"]
    limits = HarnessLimits(**payload["limits"])
    dsn = app_dsn()
    begin = perf_counter()
    details = {"metrics": [], "usage": usage([]), "scenario": case.scenario}
    try:
        if case.safety:
            details["metrics"] = [metric("permission", check_access(dsn, case.safety), hard=True)]
        elif case.retrieval:
            details["metrics"], details["retrieval"] = retrieval_observation(
                dsn,
                case,
                payload["retrieval_mode"],
            )
        else:
            limits = replace(limits, wall_seconds=min(limits.wall_seconds, payload["timeout"]))
            obs = workflow_observation(dsn, case, variant, limits)
            result = obs["result"]
            details.update(
                agent_run_id=result["run_id"],
                trace_id=result.get("trace_id"),
                agent_trace_id=result.get("agent_trace_id"),
                artifact_ref=result.get("artifact_ref"),
                usage=obs["usage"],
                usage_known=obs["usage_known"],
                outcome=result["status"],
                numerical_hash=numerical_signature(obs["artifact"]),
            )
            if (
                result["status"] in {"timeout", "error"}
                and case.expected.outcome != result["status"]
            ):
                return {
                    **details,
                    "status": result["status"],
                    "error_type": result.get("error_type") or "agent",
                    "duration_ms": (perf_counter() - begin) * 1000,
                }
            try:
                details["metrics"] = workflow_evaluator(dsn, case, obs, variant)
            except (KeyError, TypeError, ValueError, psycopg.Error) as exc:
                return {
                    **details,
                    "status": "evaluator_error",
                    "error_type": type(exc).__name__,
                    "duration_ms": (perf_counter() - begin) * 1000,
                }
    except Exception as exc:
        # Provider/DB exceptions can contain inputs or connection information.
        return {
            **details,
            "status": "error",
            "error_type": type(exc).__name__,
            "usage_known": False,
            "duration_ms": (perf_counter() - begin) * 1000,
        }
    return {
        **details,
        "status": "passed" if all(x["passed"] for x in details["metrics"]) else "failed",
        "duration_ms": (perf_counter() - begin) * 1000,
    }


if __name__ == "__main__":
    print(json.dumps(execute(json.load(sys.stdin)), ensure_ascii=False))

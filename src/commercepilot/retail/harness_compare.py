from time import perf_counter

from commercepilot.retail.agent import OperationsAgent
from commercepilot.retail.database import workflow_connection
from commercepilot.retail.fixtures import content_hash
from commercepilot.retail.harness import AGENT_VARIANTS, HarnessLimits
from commercepilot.retail.workflow import RetailWorkflow
from commercepilot.retail.workflow_models import ThreadMessage
from commercepilot.retail.workflow_storage import create_session, create_thread, get_artifact

SCENARIOS = {
    "s1": "最近30天键盘销量和库存怎么样？",
    "s3_s4": "对比双十一增长均衡利润三种策略，预算50万元，整体毛利至少15%",
}


def _score(case: str, result: dict, artifact: dict) -> tuple[bool, str | None]:
    if case == "s1":
        accepted = result["status"] == "ok" and result.get("facts", {}).get("units") == 482
        return accepted, content_hash(result["facts"]) if accepted else None
    profiles = artifact.get("strategies", {})
    baseline = artifact.get("baseline", [])
    valid = (
        result["status"] == "awaiting_confirmation"
        and len(baseline) == 3
        and set(profiles) == {"growth", "balanced", "profit"}
    )
    for strategy in profiles.values():
        valid = valid and (
            strategy["status"] == "feasible"
            and strategy["validation"]["passed"]
            and 0 <= strategy["max_subsidy_cents"] <= 50_000_000
            and [entry["scenario_id"] for entry in strategy["scenarios"]] == ["low", "base", "high"]
            and all((entry["margin_bps"] or 0) >= 1500 for entry in strategy["scenarios"])
        )
    valid = valid and all(
        row.get("unmet_demand_bps") in (0, None) or row["unmet_demand_bps"] <= 500
        for strategy in profiles.values()
        if strategy.get("status") == "feasible"
        for row in strategy["scenarios"][-1]["per_sku"]
        if row["sku"] == "LAP-A"
    )
    if not valid:
        return False, None
    # Thread IDs, prompts, and trace durations are expected to differ between controlled runs.
    numerical = {
        profile: {
            "items": entry["proposal"]["items"],
            "scenarios": [
                tuple(
                    row[key]
                    for key in (
                        "scenario_id",
                        "revenue_cents",
                        "gross_profit_cents",
                        "margin_bps",
                        "subsidy_cents",
                        "unmet_demand_qty",
                    )
                )
                for row in entry["scenarios"]
            ],
        }
        for profile, entry in profiles.items()
    }
    return True, content_hash(numerical)


def compare_harness(dsn: str, trials: int) -> dict:
    if not 1 <= trials <= 3:
        raise ValueError("对照实验的每个案例最多运行 3 次。")
    limits = HarnessLimits.from_env(multi=True)
    owner = create_session(dsn)["owner_id"]
    comparisons = []
    for variant in AGENT_VARIANTS:
        workflow = RetailWorkflow(dsn, OperationsAgent(dsn, variant=variant, limits=limits))
        for case, question in SCENARIOS.items():
            for trial in range(1, trials + 1):
                thread_id = create_thread(dsn, owner)["thread_id"]
                message = ThreadMessage(message=question)
                start = perf_counter()
                result = workflow.submit(owner, thread_id, message)
                elapsed = (perf_counter() - start) * 1000
                with workflow_connection(dsn) as conn:
                    artifact = get_artifact(conn, owner, message.message_id) or {}
                passed, numerical_hash = _score(case, result, artifact)
                harness = result.get("harness") or {}
                reports = artifact.get("specialist_reports", {})
                expected_calls = 3 if variant == "multi" and case == "s3_s4" else 0
                delegation_passed = (
                    harness.get("subagent_calls") == expected_calls
                    and harness.get("peak_research_parallelism", 0) <= 2
                    and all(
                        report["snapshot_id"] == result["snapshot_id"]
                        for report in reports.values()
                    )
                    and len(reports) == expected_calls
                )
                comparisons.append(
                    {
                        "variant": variant,
                        "case": case,
                        "trial": trial,
                        "status": result["status"],
                        "mode": result["agent_mode"],
                        "passed": passed,
                        "snapshot_id": result["snapshot_id"],
                        "duration_ms": round(elapsed, 3),
                        "model_usage": result.get("model_usage"),
                        "shared_tokens": harness.get("tokens"),
                        "usage_by_actor": harness.get("usage_by_actor"),
                        "estimated_cost": harness.get("cost"),
                        "peak_research_parallelism": harness.get("peak_research_parallelism"),
                        "delegation_passed": delegation_passed,
                        "specialist_statuses": {
                            domain: report["status"] for domain, report in reports.items()
                        },
                        "model_calls": harness.get("model_calls"),
                        "mcp_calls": harness.get("mcp_calls"),
                        "tool_calls": harness.get("tool_calls"),
                        "subagent_calls": harness.get("subagent_calls"),
                        "run_id": result["run_id"],
                        "numerical_hash": numerical_hash,
                    }
                )
    return {
        "trials_per_case": trials,
        "case_count": len(SCENARIOS),
        "runs": comparisons,
        "expected_delegation": all(run["delegation_passed"] for run in comparisons),
        "same_frozen_snapshot": len({run["snapshot_id"] for run in comparisons}) == 1,
        "same_feasible_decision": len(
            {run["numerical_hash"] for run in comparisons if run["case"] == "s3_s4"}
        )
        == 1
        and all(run["passed"] for run in comparisons if run["case"] == "s3_s4"),
    }

import json
import os
import signal
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from math import ceil
from statistics import mean
from time import perf_counter
from uuid import uuid4

from psycopg.types.json import Jsonb

from commercepilot.eval_hub.dataset import load_dataset
from commercepilot.eval_hub.repository import read_report
from commercepilot.retail.database import connect, latest_snapshot
from commercepilot.retail.fixtures import SNAPSHOT_ID, content_hash
from commercepilot.retail.harness import SKILL_VERSION, HarnessLimits


@dataclass(frozen=True)
class Budget:
    model_calls: int = 5_000
    tokens: int = 10_000_000
    cost_cny_micros: int | None = None


def git_commit() -> str | None:
    git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return git.stdout.strip() if git.returncode == 0 else None


def check_database(dsn: str) -> dict:
    with connect(dsn) as conn:
        row = conn.execute(
            "SELECT current_database() AS name,current_user AS role,"
            "pg_postmaster_start_time() AS instance",
        ).fetchone()
    if not row["name"].startswith("commercepilot_eval_"):
        raise ValueError("请使用独立的 commercepilot_eval_* 评测数据库")
    return row


def config_for_run(admin, app, variant, case_id, repeats, timeout, live, retrieval_mode, budget):
    admin_db, app_db = check_database(admin), check_database(app)
    if (
        admin_db["name"] != app_db["name"]
        or admin_db["instance"] != app_db["instance"]
        or app_db["role"] != "commercepilot_retail_app"
        or app_db["role"] == admin_db["role"]
    ):
        raise ValueError("评测管理身份和只读业务应用身份须连接同一个隔离数据库")
    with connect(app) as conn:
        snapshot = latest_snapshot(conn)
    if snapshot["snapshot_id"] != SNAPSHOT_ID:
        raise ValueError("请为评测使用只含原始冻结经营快照的新数据库")
    # 管理连接用于导入用例和写评测结果。子进程只拿到受限的业务应用连接。
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "COMMERCEPILOT_DATA_ADMIN_DSN",
            "COMMERCEPILOT_EVAL_ADMIN_DSN",
            "COMMERCEPILOT_EVAL_REVIEW_DSN",
            "COMMERCEPILOT_RETAIL_ADMIN_DSN",
            "COMMERCEPILOT_RETAIL_DSN",
            "COMMERCEPILOT_EVAL_APP_DSN",
        }
    }
    env["COMMERCEPILOT_RETAIL_DSN"] = app
    if not live:
        for key in ("COMMERCEPILOT_MODEL", "COMMERCEPILOT_EMBEDDING_MODEL"):
            env.pop(key, None)
    elif not env.get("COMMERCEPILOT_MODEL") or not env.get("COMMERCEPILOT_MODEL_API_KEY"):
        raise ValueError("真实模型实验需要配置模型与 API 凭据")
    limits = HarnessLimits.from_env(multi=True)
    if budget.cost_cny_micros is not None and not limits.price_micros_per_million_tokens:
        raise ValueError("费用上限需要模型单价配置")
    source = git_commit()
    config = {
        "agent_variant": variant,
        "case": case_id,
        "repeats": repeats,
        "timeout_seconds": timeout,
        "model_id": env.get("COMMERCEPILOT_MODEL", "offline-demo"),
        "model_mode": "live" if live else "offline",
        "embedding_model": env.get("COMMERCEPILOT_EMBEDDING_MODEL", "offline-ngram"),
        "embedding_min_score": env.get("COMMERCEPILOT_EMBEDDING_MIN_SCORE"),
        "fixture_version": snapshot["fixture_version"],
        "snapshot_id": snapshot["snapshot_id"],
        "snapshot_hash": snapshot["checksum"],
        "git_commit": source,
        "prompt_version": content_hash((variant, SKILL_VERSION, source)),
        "summary_trigger_tokens": env.get("COMMERCEPILOT_SUMMARY_TRIGGER_TOKENS", "1800"),
        "retrieval_mode": retrieval_mode,
        "harness_limits": asdict(limits),
        "budget": asdict(budget),
    }
    return config, env, limits


def run_worker(case, config, env, timeout) -> dict:
    begin = perf_counter()
    payload = {**config, "case": case.frozen()}
    with subprocess.Popen(
        [sys.executable, "-m", "commercepilot.eval_hub.worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=env,
        # 新建进程组，超时时可一起结束工作进程和它启动的 MCP 子进程。
        start_new_session=True,
    ) as proc:
        try:
            output, _ = proc.communicate(json.dumps(payload, ensure_ascii=False), timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            if isinstance(exc, KeyboardInterrupt):
                raise
            return {
                "status": "timeout",
                "error_type": "trial_deadline",
                "duration_ms": (perf_counter() - begin) * 1000,
                "usage_known": False,
            }
    if proc.returncode == 0:
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            pass
    return {
        "status": "error",
        "error_type": "worker",
        "usage_known": False,
        "duration_ms": (perf_counter() - begin) * 1000,
    }


def summarize(trials: list[dict]) -> dict:
    statuses = Counter(row["status"] for row in trials)
    executed = [r for r in trials if r["status"] != "skipped"]
    times = sorted(r["duration_ms"] for r in executed if "duration_ms" in r)
    by_scenario = {}
    for name in sorted({r["scenario"] for r in trials}):
        counts = Counter(r["status"] for r in trials if r["scenario"] == name)
        eligible = counts.total() - counts["skipped"]
        by_scenario[name] = {
            "counts": dict(counts),
            "success_rate": counts["passed"] / eligible if eligible else None,
        }
    retrieval = [r["retrieval"] for r in executed if "retrieval" in r]
    recall = [r for r in retrieval if r["recall_at_5"] is not None]
    citations = sum(r["citation_count"] for r in retrieval)
    costs = [r.get("usage", {}).get("cost_cny_micros") for r in executed]
    return {
        "scheduled": len(trials),
        "executed": len(executed),
        "statuses": dict(statuses),
        "coverage": len(executed) / len(trials) if trials else 0,
        "success_rate": statuses["passed"] / len(executed) if executed else None,
        "hard_failures": sum(
            any(m.get("hard") and not m["passed"] for m in r.get("metrics", [])) for r in executed
        ),
        "latency_ms": {
            f"p{q}": round(times[ceil(len(times) * q / 100) - 1], 3) if times else None
            for q in (50, 95)
        },
        "usage": {
            k: sum(r.get("usage", {}).get(k, 0) for r in executed)
            for k in ("model_calls", "mcp_calls", "input_tokens", "output_tokens")
        },
        "model_cost_cny_micros": sum(costs)
        if costs and all(x is not None for x in costs)
        else None,
        "unknown_usage_trials": sum(not r.get("usage_known", True) for r in executed),
        "by_scenario": by_scenario,
        "retrieval": {
            "judged": len(recall),
            "recall_at_5": mean(r["recall_at_5"] for r in recall) if recall else None,
            "mrr": mean(r["reciprocal_rank"] for r in recall) if recall else None,
            "citation_accuracy": sum(r["verified_citations"] for r in retrieval) / citations
            if citations
            else None,
        },
    }


def compare_reports(reports: list[dict]) -> dict:
    configs = [r["config"] for r in reports]
    fingerprints = {
        content_hash({k: v for k, v in cfg.items() if k not in {"agent_variant", "prompt_version"}})
        for cfg in configs
    }
    if len(fingerprints) != 1 or len({r["dataset_hash"] for r in reports}) != 1:
        raise ValueError("架构对照须使用相同问题、快照、模型、重试次数、预算和源码")
    if len({c["agent_variant"] for c in configs}) != len(reports):
        raise ValueError("对照要求互异的 Agent 模式")
    if any(r["status"] != "completed" for r in reports):
        raise ValueError("对照要求运行已完成并持久化")
    trial_sets = [{(r["case_id"], r["trial"]) for r in report["trials"]} for report in reports]
    if any(s != trial_sets[0] for s in trial_sets):
        raise ValueError("架构对照的实际运行用例和重复次数不一致")
    signatures = {}
    for report in reports:
        for row in report["trials"]:
            if row.get("numerical_hash"):
                signatures.setdefault((row["case_id"], row["trial"]), []).append(
                    row["numerical_hash"]
                )
    return {
        "dataset_hash": reports[0]["dataset_hash"],
        "variants": {
            r["config"]["agent_variant"]: {
                "eval_run_id": r["eval_run_id"],
                "summary": r["summary"],
            }
            for r in reports
        },
        "compared_numerical_trials": sum(len(s) == len(reports) for s in signatures.values()),
        "numeric_disagreements": [
            {"case_id": case_id, "trial": trial}
            for (case_id, trial), values in signatures.items()
            if len(values) == len(reports) and len(set(values)) > 1
        ],
    }


def run_experiment(
    admin: str,
    app: str,
    split: str,
    version: int,
    variant: str,
    *,
    case_id: str | None = None,
    repeats: int = 1,
    timeout: float = 120,
    live: bool = False,
    retrieval_mode: str = "hybrid",
    budget: Budget = Budget(),
) -> dict:
    if not 1 <= repeats <= 3 or not 0.1 <= timeout <= 300:
        raise ValueError("重复次数须为 1–3，单次超时须为 0.1–300 秒")
    if min(budget.model_calls, budget.tokens) < 0 or (
        budget.cost_cny_micros is not None and budget.cost_cny_micros < 0
    ):
        raise ValueError("评测预算不能为负数")
    config, env, limits = config_for_run(
        admin,
        app,
        variant,
        case_id,
        repeats,
        timeout,
        live,
        retrieval_mode,
        budget,
    )
    sha, cases = load_dataset(admin, split, version)
    selected = [case for case in cases if case_id is None or case.case_id == case_id]
    if not selected:
        raise LookupError("指定 case 不在这个数据集版本中")
    run_id = uuid4()
    trials = []
    spent_calls = spent_tokens = spent_cost = 0
    with connect(admin) as conn:
        conn.execute(
            """
            INSERT INTO evaluation.eval_runs
              (eval_run_id,split,version,dataset_hash,config,config_hash,status)
            VALUES (%s,%s,%s,%s,%s,%s,'running')
            """,
            (run_id, split, version, sha, Jsonb(config), content_hash(config)),
        )
    final_status = "interrupted"
    try:
        for case in selected:
            for trial in range(1, repeats + 1):
                turns = len(case.turns)
                # Reserve worst-case call and token exposure. Unknown worker usage consumes
                # its reservation, so a timeout cannot silently expand the experiment budget.
                reserve_calls = turns * limits.model_calls
                reserve_tokens = turns * (limits.input_tokens + limits.output_tokens)
                reserve_cost = turns * (
                    limits.estimate_cost(
                        limits.input_tokens,
                        limits.output_tokens,
                    )
                    or 0
                )
                exhausted = turns and (
                    spent_calls + reserve_calls > budget.model_calls
                    or spent_tokens + reserve_tokens > budget.tokens
                    or (
                        budget.cost_cny_micros is not None
                        and spent_cost + reserve_cost > budget.cost_cny_micros
                    )
                )
                if exhausted:
                    result = {"status": "skipped", "error_type": "experiment_budget"}
                else:
                    result = run_worker(
                        case,
                        {
                            "variant": variant,
                            "limits": asdict(limits),
                            "timeout": timeout,
                            "retrieval_mode": retrieval_mode,
                        },
                        env,
                        timeout,
                    )
                    used = result.get("usage", {})
                    known = result.get("usage_known", True)
                    spent_calls += used.get("model_calls", 0) if known else reserve_calls
                    spent_tokens += (
                        used.get("input_tokens", 0) + used.get("output_tokens", 0)
                        if known
                        else reserve_tokens
                    )
                    cost = used.get("cost_cny_micros")
                    spent_cost += cost if known and cost is not None else reserve_cost
                status = result.pop("status")
                result["scenario"] = case.scenario
                result_id = uuid4()
                with connect(admin) as conn:
                    conn.execute(
                        """
                        INSERT INTO evaluation.eval_case_results
                          (result_id,eval_run_id,case_id,trial,status,details)
                        VALUES (%s,%s,%s,%s,%s,%s)
                        """,
                        (result_id, run_id, case.case_id, trial, status, Jsonb(result)),
                    )
                trials.append({**result, "status": status})
        final_status = "completed"
    finally:
        with connect(admin) as conn:
            conn.execute(
                """
                UPDATE evaluation.eval_runs SET status=%s, ended_at=now(), summary=%s
                WHERE eval_run_id=%s
                """,
                (final_status, Jsonb(summarize(trials)), run_id),
            )
    return read_report(admin, run_id)

import argparse
import json
import os
import re
import sys
from pathlib import Path
from uuid import UUID

import psycopg

from commercepilot.eval_hub.dataset import import_dataset, list_datasets
from commercepilot.eval_hub.experiment import (
    Budget,
    check_database,
    compare_reports,
    run_experiment,
)
from commercepilot.eval_hub.repository import (
    CATEGORIES,
    list_bad_cases,
    read_report,
    read_trace,
    report_bad_case,
    update_bad_case,
)
from commercepilot.retail.database import migrate, seed
from commercepilot.retail.fixtures import SNAPSHOT_ID
from commercepilot.retail.harness import AGENT_VARIANTS
from commercepilot.retail.knowledge import ingest_knowledge


def dataset_version(value):
    match = re.fullmatch(r"(dev|holdout|regression):v([1-9][0-9]{0,8})", value)
    if not match:
        raise argparse.ArgumentTypeError("评测集格式示例 dev:v1")
    return match[1], int(match[2])


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def report_files(result, prefix):
    if prefix is None:
        return
    summary, cfg = result["summary"] or {}, result["config"]
    lines = [
        "# CommercePilot 评测报告",
        "",
        f"- Run ID `{result['eval_run_id']}`",
        f"- Dataset `{result['split']}:v{result['version']}` · `{result['dataset_hash']}`",
        f"- Variant `{cfg['agent_variant']}` · `{cfg['model_id']}`",
        f"- Git `{cfg['git_commit']}` · Config `{result['config_hash']}`",
        f"- 覆盖率 {summary.get('coverage')}，成功率 {summary.get('success_rate')}，"
        f"硬约束失败 {summary.get('hard_failures')}",
        f"- 延迟毫秒 {summary.get('latency_ms')}，用量 {summary.get('usage')}",
        f"- 模型估算成本（百万分之一元）{summary.get('model_cost_cny_micros')}",
        "",
        "| 用例 | 次数 | 结果 | 失败指标或错误 | Trace |",
        "| --- | ---: | --- | --- | --- |",
    ]
    for trial in result["trials"]:
        reason = ", ".join(m["name"] for m in trial.get("metrics", []) if not m["passed"])
        lines.append(
            f"| {trial['case_id']} | {trial['trial']} | {trial['status']} | "
            f"{reason or trial.get('error_type', '')} | {trial.get('trace_id') or ''} |"
        )
    lines += [
        "",
        "全部业务数据为模拟数据。耗时包含本机评测进程开销。"
        "缺失的模型使用量和费用不作估计，跳过的用例仅计入覆盖率。",
        "",
    ]
    prefix.parent.mkdir(parents=True, exist_ok=True)
    Path(f"{prefix}.json").write_text(dumps(result) + "\n", encoding="utf-8")
    Path(f"{prefix}.md").write_text("\n".join(lines), encoding="utf-8")


def parser():
    top = argparse.ArgumentParser(description="CommercePilot 独立 Data Hub / Eval Hub")
    commands = top.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare", help="初始化和索引独立评测库")
    register = commands.add_parser("datasets-import")
    register.add_argument("dataset", type=dataset_version)
    register.add_argument("path", type=Path)
    register.add_argument("--reviewer", required=True)
    commands.add_parser("datasets")
    trace = commands.add_parser("trace")
    trace.add_argument("trace_id", type=UUID)
    trace.add_argument("--limit", type=int, default=100)
    trace.add_argument("--offset", type=int, default=0)
    run = commands.add_parser("run")
    run.add_argument("--dataset", type=dataset_version, required=True)
    run.add_argument("--agent", choices=AGENT_VARIANTS, default="baseline")
    run.add_argument("--case")
    run.add_argument("--repeats", type=int, default=1)
    run.add_argument("--timeout", type=float, default=120)
    run.add_argument("--live", action="store_true")
    run.add_argument("--retrieval", choices=("dense", "hybrid"), default="hybrid")
    run.add_argument("--max-model-calls", type=int, default=Budget.model_calls)
    run.add_argument("--max-tokens", type=int, default=Budget.tokens)
    run.add_argument("--max-cost-cny-micros", type=int)
    run.add_argument("--output", type=Path)
    show = commands.add_parser("report")
    show.add_argument("run_id", type=UUID)
    show.add_argument("--output", type=Path)
    compare = commands.add_parser("compare")
    compare.add_argument("run_ids", type=UUID, nargs="+")
    create = commands.add_parser("bad-case-create")
    create.add_argument("--category", required=True, choices=CATEGORIES)
    create.add_argument("--description", required=True)
    origin = create.add_mutually_exclusive_group(required=True)
    origin.add_argument("--run-id", type=UUID)
    origin.add_argument("--result-id", type=UUID)
    update = commands.add_parser("bad-case-update")
    update.add_argument("bad_case_id", type=UUID)
    update.add_argument(
        "status", choices=("reviewed", "rejected", "regression_added", "fixed", "verified")
    )
    update.add_argument("--reviewer")
    update.add_argument("--root-cause")
    update.add_argument("--case")
    update.add_argument("--fix-commit")
    update.add_argument("--result-id", type=UUID)
    cases = commands.add_parser("bad-cases")
    cases.add_argument("--limit", type=int, default=20)
    cases.add_argument("--offset", type=int, default=0)
    return top


def main():
    args = parser().parse_args()
    admin = os.getenv("COMMERCEPILOT_EVAL_ADMIN_DSN")
    app = os.getenv("COMMERCEPILOT_EVAL_APP_DSN")
    if args.command in {"trace", "bad-case-create", "bad-case-update", "bad-cases"}:
        admin = os.getenv("COMMERCEPILOT_DATA_ADMIN_DSN") or admin
    try:
        if not admin:
            raise ValueError("请设置 COMMERCEPILOT_EVAL_ADMIN_DSN")
        match args.command:
            case "prepare":
                check_database(admin)
                output = {
                    "database": migrate(admin),
                    "fixture": seed(admin),
                    "knowledge": ingest_knowledge(admin, SNAPSHOT_ID),
                }
            case "datasets-import":
                check_database(admin)
                output = import_dataset(admin, *args.dataset, args.path, args.reviewer)
            case "datasets":
                check_database(admin)
                output = list_datasets(admin)
            case "trace":
                output = read_trace(admin, args.trace_id, args.limit, args.offset)
            case "run":
                if not app:
                    raise ValueError("请设置 COMMERCEPILOT_EVAL_APP_DSN")
                output = run_experiment(
                    admin,
                    app,
                    *args.dataset,
                    args.agent,
                    case_id=args.case,
                    repeats=args.repeats,
                    timeout=args.timeout,
                    live=args.live,
                    retrieval_mode=args.retrieval,
                    budget=Budget(args.max_model_calls, args.max_tokens, args.max_cost_cny_micros),
                )
                report_files(output, args.output)
            case "report":
                output = read_report(admin, args.run_id)
                report_files(output, args.output)
            case "compare":
                if not 2 <= len(set(args.run_ids)) == len(args.run_ids) <= 3:
                    raise ValueError("请提供 2–3 个不同的运行 ID")
                output = compare_reports([read_report(admin, run_id) for run_id in args.run_ids])
            case "bad-case-create":
                output = report_bad_case(
                    admin,
                    args.category,
                    args.description,
                    run_id=args.run_id,
                    result_id=args.result_id,
                )
            case "bad-case-update":
                output = update_bad_case(
                    admin,
                    args.bad_case_id,
                    args.status,
                    reviewer=args.reviewer,
                    root_cause=args.root_cause,
                    case_id=args.case,
                    fix_commit=args.fix_commit,
                    result_id=args.result_id,
                )
            case "bad-cases":
                output = list_bad_cases(admin, args.limit, args.offset)
    except (ValueError, LookupError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(f"评测数据库操作失败 ({exc.sqlstate or type(exc).__name__})", file=sys.stderr)
        return 1
    print(dumps(output))
    return int(
        args.command == "run"
        and output["summary"]["statuses"].get("passed", 0) != output["summary"]["scheduled"]
    )


if __name__ == "__main__":
    sys.exit(main())

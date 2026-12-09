import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

import psycopg
from fastapi.encoders import jsonable_encoder
from langgraph.errors import GraphRecursionError
from openai import APIError

from commercepilot.retail import database, operations
from commercepilot.retail.agent import OperationsAgent, Question
from commercepilot.retail.campaign import run_campaign
from commercepilot.retail.decision_models import CATEGORIES, DEFAULT_WEIGHTS, CampaignRequest
from commercepilot.retail.fixtures import AS_OF, SNAPSHOT_ID
from commercepilot.retail.harness import AGENT_VARIANTS
from commercepilot.retail.harness_compare import compare_harness
from commercepilot.retail.knowledge import DOMAINS, ingest_knowledge
from commercepilot.retail.mcp_client import ToolFailure, mcp_smoke
from commercepilot.retail.metrics import AnalysisScope
from commercepilot.retail.promotions import PromotionRequest
from commercepilot.retail.rag_eval import evaluate_retrieval


def scope_args(parser):
    parser.add_argument("--category", choices=("laptop", "monitor", "phone", "keyboard"))
    parser.add_argument("--sku")
    parser.add_argument("--days", type=int, default=30)


def main() -> int:
    parser = argparse.ArgumentParser(description="CommercePilot · 电商大促决策")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="在独立经营数据库中创建 schema 和权限")
    commands.add_parser("seed", help="导入固定种子的虚构经营快照")
    commands.add_parser("seed-inventory-revision", help="导入并启用固定的库存变更样本")
    commands.add_parser("health", help="使用应用身份检查原生 PostgreSQL 和快照")
    snapshot = commands.add_parser("snapshot", help="读取快照元数据、分类、行数和 run_id")
    snapshot.add_argument("--snapshot-id", default=SNAPSHOT_ID)
    scope_args(commands.add_parser("metrics", help="查询经营、库存与政策指标"))
    promotion = commands.add_parser("promotion", help="试算常规单品直降")
    scope_args(promotion)
    promotion.add_argument("--budget-cents", required=True, type=int)
    promotion.add_argument("--start", required=True, type=date.fromisoformat)
    promotion.add_argument("--campaign-days", required=True, type=int)
    promotion.add_argument("--discount", required=True, type=int, choices=(5, 10, 15, 20))
    promotion.add_argument("--min-sku-margin-bps", type=int)
    promotion.add_argument("--exclude", action="append", default=[])
    campaign = commands.add_parser("campaign", help="运行三策略三情景的确定性大促试算")
    campaign.add_argument("--snapshot-id", default=SNAPSHOT_ID)
    campaign.add_argument("--as-of", type=date.fromisoformat, default=AS_OF)
    campaign.add_argument("--start", required=True, type=date.fromisoformat)
    campaign.add_argument("--campaign-days", required=True, type=int)
    campaign.add_argument("--lookback-days", type=int, default=30)
    campaign.add_argument("--budget-cents", required=True, type=int)
    campaign.add_argument("--min-portfolio-margin-bps", required=True, type=int)
    campaign.add_argument("--category", choices=CATEGORIES, action="append")
    campaign.add_argument("--exclude", action="append", default=[])
    campaign.add_argument("--profile", choices=DEFAULT_WEIGHTS, default="balanced")
    campaign.add_argument("--weights-bps", type=int, nargs=3, metavar=("REV", "GP", "CLEARANCE"))
    campaign.add_argument("--request-id", default="campaign_001")
    campaign.add_argument("--requirements-version", type=int, default=1)
    ask = commands.add_parser("ask", help="向单运营 Agent 提问")
    ask.add_argument("message")
    ask.add_argument("--agent", choices=AGENT_VARIANTS)
    comparison = commands.add_parser("harness-compare", help="对照 baseline、deep_single 与 multi")
    comparison.add_argument("--trials", type=int, default=3, choices=range(1, 4))
    ingest = commands.add_parser("knowledge-ingest", help="分块并索引冻结经营知识")
    ingest.add_argument("--snapshot-id", default=SNAPSHOT_ID)
    commands.add_parser("mcp-smoke", help="验证 stdio 工具、资源与 Prompt")
    rag_eval = commands.add_parser("rag-eval", help="对照 dense 与 hybrid 检索")
    rag_eval.add_argument("--dataset", type=Path, default=Path("datasets/dev/rag-v1.json"))
    args = parser.parse_args()

    app = database.app_dsn()
    try:
        if args.command in {"metrics", "promotion"}:
            scope = AnalysisScope(category=args.category, sku=args.sku, days=args.days)
        match args.command:
            case "migrate":
                output = database.migrate(database.admin_dsn())
            case "seed":
                output = database.seed(database.admin_dsn())
            case "seed-inventory-revision":
                output = database.seed(database.admin_dsn(), inventory_revision=True)
            case "health":
                output = database.health(app)
            case "snapshot":
                output = database.snapshot(app, args.snapshot_id)
            case "metrics":
                output = operations.metrics(app, scope)
            case "promotion":
                output = operations.promotion(
                    app,
                    PromotionRequest(
                        scope=scope,
                        budget_cents=args.budget_cents,
                        campaign_start=args.start,
                        campaign_days=args.campaign_days,
                        discount_bps=args.discount * 100,
                        excluded_skus=args.exclude,
                        min_sku_margin_bps=args.min_sku_margin_bps,
                    ),
                )
            case "ask":
                output = OperationsAgent(app, variant=args.agent).ask(
                    Question(message=args.message).message
                )
            case "harness-compare":
                output = compare_harness(app, args.trials)
            case "knowledge-ingest":
                output = ingest_knowledge(database.admin_dsn(), args.snapshot_id)
            case "rag-eval":
                output = evaluate_retrieval(app, SNAPSHOT_ID, AS_OF, DOMAINS, args.dataset)
            case "mcp-smoke":
                output = asyncio.run(mcp_smoke(app))
            case "campaign":
                weights = {args.profile: args.weights_bps} if args.weights_bps else {}
                output = run_campaign(
                    app,
                    args.snapshot_id,
                    CampaignRequest(
                        request_id=args.request_id,
                        requirements_version=args.requirements_version,
                        as_of=args.as_of,
                        campaign_start=args.start,
                        campaign_days=args.campaign_days,
                        lookback_days=args.lookback_days,
                        categories=args.category or CATEGORIES,
                        budget_cents=args.budget_cents,
                        min_portfolio_margin_bps=args.min_portfolio_margin_bps,
                        excluded_skus=args.exclude,
                        objective_profile=args.profile,
                        objective_weights_bps=weights,
                    ),
                )
    except (OSError, ValueError, LookupError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        # Avoid printing a DSN or database parameters from a connection error.
        print(exc.diag.message_primary or type(exc).__name__, file=sys.stderr)
        return 1
    except (APIError, GraphRecursionError) as exc:
        print(f"模型调用未完成 ({type(exc).__name__})", file=sys.stderr)
        return 1
    except ToolFailure as exc:
        print(f"{exc.code} {exc}", file=sys.stderr)
        return 1
    print(json.dumps(jsonable_encoder(output), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

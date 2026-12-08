import argparse
import json
import sys
from datetime import date

import psycopg
from fastapi.encoders import jsonable_encoder
from langgraph.errors import GraphRecursionError
from openai import APIError

from commercepilot.retail import database, operations
from commercepilot.retail.agent import OperationsAgent, Question
from commercepilot.retail.fixtures import SNAPSHOT_ID
from commercepilot.retail.metrics import AnalysisScope
from commercepilot.retail.promotions import PromotionRequest


def scope_args(parser):
    parser.add_argument("--category", choices=("laptop", "monitor", "phone", "keyboard"))
    parser.add_argument("--sku")
    parser.add_argument("--days", type=int, default=30)


def main() -> int:
    parser = argparse.ArgumentParser(description="CommercePilot · 电商大促决策")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="在独立经营数据库中创建 schema 和权限")
    commands.add_parser("seed", help="导入固定种子的虚构经营快照")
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
    ask = commands.add_parser("ask", help="向单运营 Agent 提问")
    ask.add_argument("message")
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
                output = OperationsAgent(app).ask(Question(message=args.message).message)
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
    print(json.dumps(jsonable_encoder(output), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

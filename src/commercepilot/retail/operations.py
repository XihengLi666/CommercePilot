from datetime import UTC, datetime

from commercepilot.retail.database import record_run
from commercepilot.retail.metrics import AnalysisScope, operating_metrics
from commercepilot.retail.promotions import PromotionRequest, preview_promotion


def trace_result(dsn: str, component: str, started: datetime, tool: str, result: dict) -> dict:
    trace = record_run(
        dsn,
        component,
        started,
        result,
        (
            (
                "tool.completed",
                {
                    "tool": tool,
                    "query_id": str(result["query_id"]),
                    "row_count": len(result.get("items", result.get("skus", []))),
                },
            ),
        ),
    )
    return {**result, **trace}


def metrics(dsn: str, scope: AnalysisScope) -> dict:
    started = datetime.now(UTC)
    return trace_result(
        dsn, "retail.metrics", started, "get_operating_metrics", operating_metrics(dsn, scope)
    )


def promotion(dsn: str, request: PromotionRequest) -> dict:
    started = datetime.now(UTC)
    return trace_result(
        dsn, "retail.promotion", started, "draft_direct_discount", preview_promotion(dsn, request)
    )

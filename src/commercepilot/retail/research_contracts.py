from dataclasses import asdict, dataclass
from typing import Any, Literal

from commercepilot.retail.decision_models import CampaignRequest

ResearchDomain = Literal["business", "market", "supply"]


@dataclass(frozen=True)
class ResearchRole:
    domain: ResearchDomain
    name: str
    description: str
    operators: tuple[str, ...]
    skill_slug: str
    direction: str


ROLES = (
    ResearchRole(
        "business",
        "business-analyst",
        "调查成交、比较窗口及渠道归因。",
        ("get_sales_metrics", "compare_sales_windows", "get_traffic_metrics"),
        "sales-analysis",
        "target_overstock",
    ),
    ResearchRole(
        "market",
        "market-research",
        "核对可比报价、观测时间及跟价机会。",
        ("get_competitor_prices", "get_product"),
        "market-research",
        "market_response",
    ),
    ResearchRole(
        "supply",
        "supply-chain",
        "核对库存、预留量和已观测在途供给。",
        ("get_inventory_metrics", "get_supply_risk"),
        "supply-analysis",
        "limited_markdown",
    ),
)
BY_NAME = {role.name: role for role in ROLES}
BY_DOMAIN = {role.domain: role for role in ROLES}


def eligible_roles(request: CampaignRequest) -> tuple[ResearchRole, ...]:
    """Only broad cross-category planning warrants independent exploration in this milestone."""
    return ROLES if len(request.categories) >= 2 and request.campaign_days >= 3 else ()


@dataclass(frozen=True)
class ReportEnvelope:
    report_id: str
    domain: ResearchDomain
    snapshot_id: str
    requirements_version: int
    task_scope: dict
    facts: tuple[dict[str, Any], ...] = ()
    evidence_ids: tuple[str, ...] = ()
    query_ids: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    findings: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    recommendations: tuple[str, ...] = ()
    confidence_label: Literal["grounded", "limited"] = "limited"
    dependencies: tuple[str, ...] = ()
    status: Literal["ok", "partial", "timeout", "error"] = "partial"
    source_report_id: str | None = None

    def payload(self) -> dict:
        return asdict(self)

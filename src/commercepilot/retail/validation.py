from dataclasses import dataclass

from commercepilot.retail.decision_models import (
    BPS,
    DISCOUNT_TIERS,
    CampaignRequest,
    Offer,
    Policy,
    Product,
    Proposal,
    Snapshot,
)
from commercepilot.retail.pricing import calculate_price
from commercepilot.retail.simulation import ScenarioResult, SkuResult, simulate_campaign


def check_snapshot(snapshot: Snapshot, request: CampaignRequest) -> None:
    if snapshot.as_of != request.as_of or snapshot.lookback_days != request.lookback_days:
        raise ValueError("请求日期或历史窗口与冻结输入不一致。")
    if not snapshot.products or len({p.sku for p in snapshot.products}) != len(snapshot.products):
        raise ValueError("活动快照必须包含有效且不重复的 SKU。")
    if not 0 <= snapshot.max_key_sku_unmet_bps <= BPS:
        raise ValueError("重点 SKU 缺货上限超出基点范围。")
    for product in snapshot.products:
        demand = product.demand
        if (
            product.category not in request.categories
            or product.inventory_date > snapshot.as_of
            or (product.quote and product.quote.observed_at > snapshot.as_of)
            or not 0 <= product.safety_qty <= product.available_qty
            or product.list_price_cents <= 0
            or product.unit_cost_cents < 0
            or product.completed_units < 0
            or demand.seasonal_factor_bps <= 0
            or demand.elasticity_bps < 0
            or demand.zero_history_daily_bps <= 0
            or len(demand.multipliers_bps) != 3
            or min(demand.multipliers_bps) <= 0
        ):
            raise ValueError(f"SKU {product.sku} 的库存、经营范围或需求配置不符合冻结输入契约。")


def policy_issue(policy: Policy | None, request: CampaignRequest) -> str | None:
    if not policy or not policy.covers(request):
        return "no_policy_for_campaign_window"
    if request.campaign_days > policy.max_campaign_days:
        return "campaign_exceeds_policy_duration"
    return None


def offer_issue(
    product: Product, offer: Offer, policy: Policy, request: CampaignRequest
) -> str | None:
    if offer.discount_bps not in DISCOUNT_TIERS[1:]:
        return "invalid_discount"
    if offer.sku in request.excluded_skus or offer.sku in policy.prohibited_skus:
        return "sku_excluded"
    if not 0 < offer.promo_cap_qty <= product.sellable_qty:
        return "cap_outside_sellable_inventory"
    price, subsidy = calculate_price(product.list_price_cents, offer.discount_bps)
    if price <= 0 or subsidy <= 0:
        return "invalid_promo_price"
    if (price - product.unit_cost_cents) * BPS < price * policy.sku_min_margin_bps:
        return "sku_margin_below_policy"
    return None


def high_demand_allowed(sale: SkuResult, max_unmet_bps: int) -> bool:
    return sale.unmet_demand_qty * BPS <= sale.potential_demand_qty * max_unmet_bps


@dataclass(frozen=True)
class Validation:
    issues: tuple[str, ...]
    max_subsidy_cents: int
    scenarios: tuple[ScenarioResult, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.issues


def validate_proposal(
    snapshot: Snapshot, request: CampaignRequest, proposal: Proposal
) -> Validation:
    """Check the proposal against frozen inputs independently of search."""
    check_snapshot(snapshot, request)
    policy = snapshot.policy
    if issue := policy_issue(policy, request):
        return Validation((issue,), 0)
    assert policy is not None
    if (
        proposal.snapshot_id != snapshot.snapshot_id
        or proposal.request_id != request.request_id
        or proposal.requirements_version != request.requirements_version
        or proposal.policy_version != policy.version
        or proposal.model_version != snapshot.model_version
    ):
        return Validation(("proposal_version_mismatch",), 0)
    if len({offer.sku for offer in proposal.items}) != len(proposal.items):
        return Validation(("duplicate_offer_sku",), 0)

    products = {product.sku: product for product in snapshot.products}
    issues = []
    reserved = 0
    for offer in proposal.items:
        product = products.get(offer.sku)
        issue = offer_issue(product, offer, policy, request) if product else "sku_outside_campaign"
        if issue:
            issues.append(f"{issue}:{offer.sku}")
        else:
            _, subsidy = calculate_price(product.list_price_cents, offer.discount_bps)
            reserved += subsidy * offer.promo_cap_qty
    # 所有名额均被兑换时也必须在预算内，后续再逐个情景检查实际补贴。
    if reserved > request.budget_cents:
        issues.append("budget_exceeded_at_full_redemption")
    if issues:
        return Validation(tuple(issues), reserved)

    # 从提案和冻结输入重新跑三种情景。搜索阶段保存的汇总分数仅用于排序。
    scenarios = simulate_campaign(snapshot, request, proposal.items)
    caps = {offer.sku: offer.promo_cap_qty for offer in proposal.items}
    for scenario in scenarios:
        if not scenario.revenue_cents or (
            scenario.gross_profit_cents * BPS
            < scenario.revenue_cents * request.min_portfolio_margin_bps
        ):
            issues.append(f"portfolio_margin_failed:{scenario.scenario_id}")
        if scenario.subsidy_cents > reserved:
            issues.append(f"scenario_subsidy_exceeds_reserve:{scenario.scenario_id}")
        for sale in scenario.per_sku:
            if sale.promo_qty > caps.get(sale.sku, 0):
                issues.append(f"scenario_cap_exceeded:{scenario.scenario_id}:{sale.sku}")
            if sale.ending_inventory < products[sale.sku].safety_qty:
                issues.append(f"scenario_safety_stock_breached:{scenario.scenario_id}:{sale.sku}")
    for sale in scenarios[-1].per_sku:
        if products[sale.sku].key_sku and not high_demand_allowed(
            sale, snapshot.max_key_sku_unmet_bps
        ):
            issues.append(f"key_sku_unmet_limit_exceeded:{sale.sku}")
    return Validation(tuple(issues), reserved, scenarios)

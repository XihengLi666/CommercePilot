from dataclasses import dataclass
from datetime import date, timedelta

from commercepilot.retail.decision_models import (
    BPS,
    SCENARIOS,
    CampaignRequest,
    Offer,
    Product,
    Snapshot,
)
from commercepilot.retail.pricing import calculate_price, round_half_up


def ratio_bps(numerator: int, denominator: int) -> int | None:
    return round_half_up(numerator * BPS, denominator) if denominator else None


def daily_demand(product: Product, observed_days: int, scenario: int, discount_bps: int) -> int:
    config = product.demand
    # 有历史时取观测窗口的日均成交量。无历史 SKU 使用需求配置中的日销量先验。
    daily_numerator = (
        product.completed_units if product.completed_units else config.zero_history_daily_bps
    )
    daily_denominator = observed_days if product.completed_units else BPS
    elasticity_factor = BPS**2 + config.elasticity_bps * discount_bps
    return round_half_up(
        daily_numerator
        * config.seasonal_factor_bps
        * config.multipliers_bps[scenario]
        * elasticity_factor,
        daily_denominator * BPS**4,
    )


@dataclass(frozen=True)
class DayResult:
    day: date
    potential_demand_qty: int
    regular_qty: int
    promo_qty: int
    unmet_demand_qty: int
    ending_inventory: int
    remaining_promo_cap_qty: int


@dataclass(frozen=True)
class SkuResult:
    sku: str
    potential_demand_qty: int
    regular_qty: int
    promo_qty: int
    unmet_demand_qty: int
    unmet_demand_bps: int | None
    revenue_cents: int
    cost_cents: int
    gross_profit_cents: int
    subsidy_cents: int
    ending_inventory: int
    days: tuple[DayResult, ...]


@dataclass(frozen=True)
class ScenarioResult:
    scenario_id: str
    model_version: int
    snapshot_id: str
    per_sku: tuple[SkuResult, ...]
    revenue_cents: int
    cost_cents: int
    gross_profit_cents: int
    margin_bps: int | None
    subsidy_cents: int
    unmet_demand_qty: int
    ending_inventory: int
    clearance_rate_bps: int | None
    warnings: tuple[str, ...]


def simulate_sku(
    product: Product,
    offer: Offer,
    request: CampaignRequest,
    scenario: int,
    daily_factors_bps: tuple[int, ...] | None = None,
) -> SkuResult:
    regular_daily = daily_demand(product, request.lookback_days, scenario, 0)
    promo_daily = daily_demand(product, request.lookback_days, scenario, offer.discount_bps)
    price, subsidy_per_unit = calculate_price(product.list_price_cents, offer.discount_bps)
    inventory = product.available_qty
    cap = offer.promo_cap_qty
    days = []
    for offset in range(request.campaign_days):
        factor = daily_factors_bps[offset] if daily_factors_bps else BPS
        expected_promo = round_half_up(promo_daily * factor, BPS)
        expected_regular = round_half_up(regular_daily * factor, BPS)
        promo_demand = min(cap, expected_promo)
        # 按优惠需求占当天预计优惠需求的比例分配时段，剩余时段按原价日需求折算。
        # 当优惠额度已经用完时，当天的需求全部按原价计算。
        regular_demand = (
            round_half_up(expected_regular * (expected_promo - promo_demand), expected_promo)
            if promo_demand
            else expected_regular
        )
        # 每天先预留安全库存，优惠成交优先占用可售量。
        # 两种成交都消耗库存，优惠额度只扣实际优惠成交件数。
        sellable = inventory - product.safety_qty
        promo_qty = min(promo_demand, sellable)
        regular_qty = min(regular_demand, sellable - promo_qty)
        demand = promo_demand + regular_demand
        inventory -= promo_qty + regular_qty
        cap -= promo_qty
        days.append(
            DayResult(
                day=request.campaign_start + timedelta(days=offset),
                potential_demand_qty=demand,
                regular_qty=regular_qty,
                promo_qty=promo_qty,
                unmet_demand_qty=demand - promo_qty - regular_qty,
                ending_inventory=inventory,
                remaining_promo_cap_qty=cap,
            )
        )

    regular_qty = sum(day.regular_qty for day in days)
    promo_qty = sum(day.promo_qty for day in days)
    demand = sum(day.potential_demand_qty for day in days)
    unmet = demand - regular_qty - promo_qty
    revenue = regular_qty * product.list_price_cents + promo_qty * price
    cost = (regular_qty + promo_qty) * product.unit_cost_cents
    return SkuResult(
        product.sku,
        demand,
        regular_qty,
        promo_qty,
        unmet,
        ratio_bps(unmet, demand),
        revenue,
        cost,
        revenue - cost,
        promo_qty * subsidy_per_unit,
        inventory,
        tuple(days),
    )


def simulate_campaign(
    snapshot: Snapshot,
    request: CampaignRequest,
    offers: tuple[Offer, ...],
    *,
    daily_factors_bps: tuple[int, ...] | None = None,
) -> tuple[ScenarioResult, ...]:
    """Simulate an already structurally checked plan, including unpromoted products."""
    products = tuple(sorted(snapshot.products, key=lambda product: product.sku))
    by_sku = {offer.sku: offer for offer in offers}
    clearance_inventory = sum(product.available_qty for product in products if product.overstock)
    zero_history = tuple(product.sku for product in products if product.completed_units == 0)
    results = []
    for index, scenario in enumerate(SCENARIOS):
        sales = tuple(
            simulate_sku(
                product,
                by_sku.get(product.sku, Offer(product.sku, 0, 0)),
                request,
                index,
                daily_factors_bps,
            )
            for product in products
        )
        revenue = sum(sale.revenue_cents for sale in sales)
        cost = sum(sale.cost_cents for sale in sales)
        clearance = sum(
            sale.regular_qty + sale.promo_qty
            for product, sale in zip(products, sales, strict=True)
            if product.overstock
        )
        warnings = [f"{sku} 使用零历史销量先验" for sku in zero_history]
        if not revenue:
            warnings.append("无销售，无法通过组合毛利校验")
        results.append(
            ScenarioResult(
                scenario_id=scenario,
                model_version=snapshot.model_version,
                snapshot_id=snapshot.snapshot_id,
                per_sku=sales,
                revenue_cents=revenue,
                cost_cents=cost,
                gross_profit_cents=revenue - cost,
                margin_bps=ratio_bps(revenue - cost, revenue),
                subsidy_cents=sum(sale.subsidy_cents for sale in sales),
                unmet_demand_qty=sum(sale.unmet_demand_qty for sale in sales),
                ending_inventory=sum(sale.ending_inventory for sale in sales),
                clearance_rate_bps=ratio_bps(clearance, clearance_inventory),
                warnings=tuple(warnings),
            )
        )
    return tuple(results)

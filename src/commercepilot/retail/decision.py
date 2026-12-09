from dataclasses import asdict, dataclass, replace

from commercepilot.retail.decision_models import (
    BPS,
    DEFAULT_WEIGHTS,
    DISCOUNT_TIERS,
    ENGINE_VERSION,
    SCENARIOS,
    CampaignRequest,
    Offer,
    Policy,
    Product,
    Proposal,
    Snapshot,
    Weights,
)
from commercepilot.retail.fixtures import content_hash
from commercepilot.retail.pricing import calculate_price
from commercepilot.retail.simulation import daily_demand, simulate_campaign, simulate_sku
from commercepilot.retail.validation import (
    check_snapshot,
    high_demand_allowed,
    offer_issue,
    policy_issue,
    validate_proposal,
)

BEAM_WIDTH = 32
CAP_PERCENTAGES = (25, 50, 100)


@dataclass(frozen=True)
class Option:
    offer: Offer
    reserve: int
    revenue: tuple[int, ...]
    profit: tuple[int, ...]
    clearance_units: int


@dataclass(frozen=True)
class State:
    choices: tuple[int, ...] = ()
    reserve: int = 0
    revenue: tuple[int, ...] = (0, 0, 0)
    profit: tuple[int, ...] = (0, 0, 0)
    clearance_units: int = 0

    def add(self, index: int, option: Option):
        return State(
            (*self.choices, index),
            self.reserve + option.reserve,
            tuple(a + b for a, b in zip(self.revenue, option.revenue, strict=True)),
            tuple(a + b for a, b in zip(self.profit, option.profit, strict=True)),
            self.clearance_units + option.clearance_units,
        )


@dataclass(frozen=True)
class ReferenceScales:
    revenue_cents: int
    gross_profit_cents: int
    clearance_inventory_qty: int

    def numerator(self, state: State, weights: Weights) -> int:
        revenue, profit, clearance = (
            self.revenue_cents,
            self.gross_profit_cents,
            self.clearance_inventory_qty,
        )
        # 金额和件数分别除以对应基准，再乘同一个公分母，排序时可直接比较整数。
        return (
            weights[0] * state.revenue[1] * profit * clearance
            + weights[1] * state.profit[1] * revenue * clearance
            + weights[2] * state.clearance_units * revenue * profit
        )

    @property
    def denominator(self) -> int:
        return BPS * self.revenue_cents * self.gross_profit_cents * self.clearance_inventory_qty


def candidate_offers(product: Product, request: CampaignRequest) -> tuple[Offer, ...]:
    options = [Offer(product.sku, 0, 0)]
    for discount in DISCOUNT_TIERS[1:]:
        largest_cap = min(
            product.sellable_qty,
            daily_demand(product, request.lookback_days, 2, discount) * request.campaign_days,
        )
        if largest_cap:
            caps = {1, *((largest_cap * percent + 99) // 100 for percent in CAP_PERCENTAGES)}
            options.extend(Offer(product.sku, discount, cap) for cap in sorted(caps))
    return tuple(options)


def _options(snapshot: Snapshot, request: CampaignRequest, policy: Policy):
    groups = []
    risk_rejections = []
    for product in snapshot.products:
        options = []
        for offer in candidate_offers(product, request):
            if offer.discount_bps and offer_issue(product, offer, policy, request):
                continue
            price, subsidy = calculate_price(product.list_price_cents, offer.discount_bps)
            # 搜索预占所有优惠名额用完时的最高补贴，保证预算不依赖某个情景的销量。
            reserve = subsidy * offer.promo_cap_qty
            if reserve > request.budget_cents:
                continue
            high = simulate_sku(product, offer, request, 2)
            if product.key_sku and not high_demand_allowed(high, snapshot.max_key_sku_unmet_bps):
                quote = product.quote
                risk_rejections.append(
                    {
                        **asdict(offer),
                        "potential_demand_qty": high.potential_demand_qty,
                        "unmet_demand_qty": high.unmet_demand_qty,
                        "unmet_demand_bps": high.unmet_demand_bps,
                        "promo_price_cents": price,
                        "quote_source_id": quote.source_id if quote else None,
                        "market_match": bool(
                            quote and price <= quote.price_cents < product.list_price_cents
                        ),
                    }
                )
                continue
            low = simulate_sku(product, offer, request, 0)
            base = simulate_sku(product, offer, request, 1)
            sales = (low, base, high)
            options.append(
                Option(
                    offer,
                    reserve,
                    tuple(result.revenue_cents for result in sales),
                    tuple(result.gross_profit_cents for result in sales),
                    base.regular_qty + base.promo_qty if product.overstock else 0,
                )
            )
        groups.append(tuple(options))
    return tuple(groups), risk_rejections


def _margin_slacks(state: State, minimum: int) -> tuple[int, ...]:
    return tuple(
        profit * BPS - revenue * minimum
        for revenue, profit in zip(state.revenue, state.profit, strict=True)
    )


def _rank(state: State, reference: ReferenceScales, weights: Weights) -> tuple:
    return -reference.numerator(state, weights), state.choices


def _search(groups, request, reference, weights, width) -> tuple[State | None, dict]:
    if any(not group for group in groups):
        return None, {"examined": 0, "truncated": False}
    beam = [State()]
    pruned = False
    examined = 0
    minimum = request.min_portfolio_margin_bps
    for step, group in enumerate(groups, 1):
        next_states = [
            state.add(index, option)
            for state in beam
            for index, option in enumerate(group)
            if option.reserve + state.reserve <= request.budget_cents
        ]
        examined += len(next_states)
        # 等所有 SKU 加入后再按组合毛利硬约束筛选，后续高毛利商品可以弥补部分亏损。
        if step == len(groups):
            next_states = [
                state
                for state in next_states
                if all(state.revenue) and min(_margin_slacks(state, minimum)) >= 0
            ]
            best = min(next_states, key=lambda s: _rank(s, reference, weights), default=None)
            return best, {"examined": examined, "truncated": pruned}
        if len(next_states) <= width:
            beam = next_states
        else:
            pruned = True
            # 约一半名额留给目标分高的候选，其余优先留给最差情景仍有较大毛利余量的候选。
            best = sorted(next_states, key=lambda s: _rank(s, reference, weights))[
                : (width + 1) // 2
            ]
            repair = sorted(
                next_states,
                key=lambda s: (-min(_margin_slacks(s, minimum)), s.reserve, s.choices),
            )
            # dict insertion order keeps the best states first and deduplicates the two lists.
            beam = list(dict.fromkeys([*best, *repair]))[:width]
    return None, {"examined": examined, "truncated": pruned}


def _baseline_state(groups, request) -> State | None:
    if not all(group and group[0].offer.discount_bps == 0 for group in groups):
        return None
    state = State()
    for group in groups:
        state = state.add(0, group[0])
    if all(state.revenue) and min(_margin_slacks(state, request.min_portfolio_margin_bps)) >= 0:
        return state
    return None


def _strategy_result(snapshot, request, groups, state, reference, weights, baseline) -> dict:
    policy = snapshot.policy
    assert policy is not None
    offers = tuple(
        group[index].offer
        for group, index in zip(groups, state.choices, strict=True)
        if group[index].offer.discount_bps
    )
    proposal = Proposal(
        request.request_id,
        snapshot.snapshot_id,
        request.requirements_version,
        policy.version,
        snapshot.model_version,
        offers,
    )
    validation = validate_proposal(snapshot, request, proposal)
    if not validation.passed:
        return {"status": "error", "validation": {"passed": False, "issues": validation.issues}}

    products = {product.sku: product for product in snapshot.products}
    items = []
    for offer in offers:
        product = products[offer.sku]
        price, subsidy = calculate_price(product.list_price_cents, offer.discount_bps)
        items.append(
            {
                **asdict(offer),
                "list_price_cents": product.list_price_cents,
                "promo_price_cents": price,
                "sku_margin_bps": (price - product.unit_cost_cents) * BPS // price,
                "max_subsidy_cents": subsidy * offer.promo_cap_qty,
            }
        )
    return {
        "status": "feasible",
        "proposal": {**asdict(proposal), "items": items},
        "validation": {"passed": True, "issues": []},
        "max_subsidy_cents": validation.max_subsidy_cents,
        "remaining_budget_cents": request.budget_cents - validation.max_subsidy_cents,
        "objective": {
            "numerator": reference.numerator(state, weights),
            "denominator": reference.denominator,
        },
        "scenarios": [asdict(result) for result in validation.scenarios],
        "baseline_comparison": {
            result.scenario_id: {
                "delta_revenue_cents": result.revenue_cents - reference_case.revenue_cents,
                "delta_gross_profit_cents": result.gross_profit_cents
                - reference_case.gross_profit_cents,
            }
            for result, reference_case in zip(validation.scenarios, baseline, strict=True)
        },
    }


def simulation_input_hash(
    snapshot: Snapshot,
    request: CampaignRequest,
    *,
    beam_width: int = BEAM_WIDTH,
) -> str:
    canonical = replace(snapshot, products=tuple(sorted(snapshot.products, key=lambda p: p.sku)))
    return content_hash(
        (ENGINE_VERSION, asdict(canonical), request.model_dump(mode="json"), beam_width)
    )


def optimize_campaign(
    snapshot: Snapshot, request: CampaignRequest, *, beam_width: int = BEAM_WIDTH
) -> dict:
    """Run an offline, deterministic search on one frozen campaign input."""
    check_snapshot(snapshot, request)
    if not 1 <= beam_width <= 128:
        raise ValueError("beam_width 必须在 1 到 128 之间。")
    snapshot = replace(snapshot, products=tuple(sorted(snapshot.products, key=lambda p: p.sku)))
    baseline = simulate_campaign(snapshot, request, ())
    reference = ReferenceScales(
        max(1, baseline[1].revenue_cents),
        max(1, abs(baseline[1].gross_profit_cents)),
        max(1, sum(product.available_qty for product in snapshot.products if product.overstock)),
    )
    request_data = request.model_dump(mode="json")
    result = {
        "engine_version": ENGINE_VERSION,
        "model_version": snapshot.model_version,
        "snapshot_id": snapshot.snapshot_id,
        "fixture_version": snapshot.fixture_version,
        "input_hash": simulation_input_hash(snapshot, request, beam_width=beam_width),
        "request": request_data,
        "status": "needs_review",
        "synthetic": True,
        "policy": asdict(snapshot.policy) if snapshot.policy else None,
        "baseline": [asdict(scenario) for scenario in baseline],
        "objective_scales": asdict(reference),
        "strategies": {},
        "assumptions": {
            "calendar": "Asia/Shanghai",
            "scenario_ids": SCENARIOS,
            "discount_tiers_bps": DISCOUNT_TIERS,
            "cap_percentages": CAP_PERCENTAGES,
            "include_one_unit_cap": True,
            "daily_cap_rule": "round_half_up_list_demand_over_remaining_day_fraction",
            "beam_width": beam_width,
            "max_key_sku_unmet_bps": snapshot.max_key_sku_unmet_bps,
            "inbound_inventory_included": False,
            "budget_scope": "single_sku_discount_only",
            "limits": [
                "需求参数为模拟假设，增量及缺货情景指标用于比较模拟结果。",
                "有限候选域的确定性搜索，无全局最优保证。",
            ],
        },
        "evidence": [asdict(product) for product in snapshot.products],
    }
    if issue := policy_issue(snapshot.policy, request):
        return {**result, "issues": [issue]}
    assert snapshot.policy is not None
    groups, rejected = _options(snapshot, request, snapshot.policy)
    result["risk_rejections"] = rejected
    result["conflicts"] = [entry for entry in rejected if entry["market_match"]]
    result["candidate_counts"] = {
        product.sku: len(group) for product, group in zip(snapshot.products, groups, strict=True)
    }
    weights = {**DEFAULT_WEIGHTS, **request.objective_weights_bps}
    searches = {
        profile: _search(groups, request, reference, profile_weights, beam_width)
        for profile, profile_weights in weights.items()
    }
    # 合并各权重找到的可行组合，再按每套权重各自排序，允许策略采用同一个合规方案。
    feasible = [state for state, _ in searches.values() if state is not None]
    if state := _baseline_state(groups, request):
        feasible.append(state)
    for profile, profile_weights in weights.items():
        _, search = searches[profile]
        best = min(feasible, key=lambda s: _rank(s, reference, profile_weights), default=None)
        if best is not None:
            strategy = _strategy_result(
                snapshot,
                request,
                groups,
                best,
                reference,
                profile_weights,
                baseline,
            )
        else:
            # 搜索一旦裁剪过候选，未找到方案只能说明这次没找到，完整搜索才可判定无解。
            strategy = {"status": "no_feasible_found" if search["truncated"] else "infeasible"}
        result["strategies"][profile] = {
            **strategy,
            "weights_bps": dict(
                zip(("revenue", "gross_profit", "clearance"), profile_weights, strict=True)
            ),
            "weight_source": "request" if profile in request.objective_weights_bps else "default",
            "search": search,
        }
    statuses = {strategy["status"] for strategy in result["strategies"].values()}
    selected_status = result["strategies"][request.objective_profile]["status"]
    result["status"] = "error" if "error" in statuses else selected_status
    return result

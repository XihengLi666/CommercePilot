import json
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from itertools import product as combinations
from pathlib import Path

import pytest

from commercepilot.retail.decision import optimize_campaign
from commercepilot.retail.decision_models import (
    CampaignRequest,
    DemandConfig,
    Offer,
    Policy,
    Product,
    Proposal,
    Quote,
    Snapshot,
)
from commercepilot.retail.reconciliation import reconcile_research
from commercepilot.retail.simulation import daily_demand, simulate_campaign
from commercepilot.retail.validation import validate_proposal


@pytest.fixture
def golden():
    source = json.loads(Path("fixtures/retail/golden_small.json").read_text(encoding="utf-8"))
    as_of = date.fromisoformat(source["as_of"])
    request = CampaignRequest(
        as_of=as_of,
        campaign_start=date.fromisoformat(source["campaign_start"]),
        campaign_days=source["campaign_days"],
        lookback_days=7,
        budget_cents=50_000_000,
        min_portfolio_margin_bps=1500,
    )
    config = DemandConfig(
        source["seasonal_factor_bps"],
        source["elasticity_bps"],
        tuple(source["scenario_multipliers_bps"][name] for name in ("low", "base", "high")),
    )
    categories = {"LAP": "laptop", "MON": "monitor", "PHO": "phone", "KEY": "keyboard"}
    products = tuple(
        Product(
            row["sku"],
            categories[row["sku"][:3]],
            row["list_price_cents"],
            row["unit_cost_cents"],
            row["available_qty"],
            source["safety_qty"],
            row["base_demand_qty"],
            row["sku"] in {"MON-B", "KEY-D"},
            row["sku"] in source["key_skus"],
            as_of,
            config,
            Quote(f"fixture:{row['sku']}", as_of, row["competitor_price_cents"]),
        )
        for row in source["products"]
    )
    policy = Policy("retail-promotion", 1, as_of, None, 1500, (), 14)
    return Snapshot(
        source["id"],
        "golden-v4",
        as_of,
        7,
        1,
        products,
        policy,
        source["max_key_sku_unmet_bps"],
    ), request


def proposal(snapshot, request, *offers):
    return Proposal(
        request.request_id,
        snapshot.snapshot_id,
        request.requirements_version,
        snapshot.policy.version,
        snapshot.model_version,
        offers,
    )


def test_golden_hand_calculation_and_daily_conservation(golden):
    snapshot, request = golden
    offers = (Offer("MON-B", 1000, 80), Offer("KEY-D", 1000, 100))
    plan = proposal(snapshot, request, *offers)
    checked = validate_proposal(snapshot, request, plan)
    assert checked.passed
    assert checked.max_subsidy_cents == 1_100_000
    assert validate_proposal(
        snapshot,
        request.model_copy(update={"budget_cents": 1_099_999}),
        plan,
    ).issues == ("budget_exceeded_at_full_redemption",)
    base = checked.scenarios[1]
    assert (base.revenue_cents, base.gross_profit_cents, base.clearance_rate_bps) == (
        55_840_000,
        13_506_000,
        2900,
    )
    sales = {row.sku: row for row in base.per_sku}
    monitor, keyboard = sales["MON-B"], sales["KEY-D"]
    assert (monitor.promo_qty, monitor.regular_qty, monitor.revenue_cents) == (80, 14, 8_600_000)
    assert (keyboard.promo_qty, keyboard.regular_qty, keyboard.revenue_cents) == (
        100,
        38,
        3_840_000,
    )
    assert [(d.promo_qty, d.regular_qty) for d in monitor.days[-2:]] == [(10, 3), (0, 11)]
    assert checked.scenarios[0].revenue_cents == 45_660_000

    caps = {offer.sku: offer.promo_cap_qty for offer in offers}
    for scenario in checked.scenarios:
        for sku, result in zip(sorted(snapshot.products, key=lambda p: p.sku), scenario.per_sku):
            opening, cap = sku.available_qty, caps.get(sku.sku, 0)
            for day in result.days:
                assert (
                    day.potential_demand_qty
                    == day.regular_qty + day.promo_qty + day.unmet_demand_qty
                )
                assert day.ending_inventory == opening - day.regular_qty - day.promo_qty
                assert day.ending_inventory >= sku.safety_qty
                assert 0 <= day.remaining_promo_cap_qty == cap - day.promo_qty
                opening, cap = day.ending_inventory, day.remaining_promo_cap_qty
            assert result.promo_qty <= caps.get(sku.sku, 0)


def test_validator_blocks_high_demand_conflict_and_invalid_proposals(golden):
    snapshot, request = golden
    laptop_discount = Offer("LAP-A", 1000, 65)
    conflicted = validate_proposal(snapshot, request, proposal(snapshot, request, laptop_discount))
    assert conflicted.issues == ("key_sku_unmet_limit_exceeded:LAP-A",)
    laptop = next(row for row in conflicted.scenarios[-1].per_sku if row.sku == "LAP-A")
    assert (laptop.potential_demand_qty, laptop.unmet_demand_qty, laptop.unmet_demand_bps) == (
        70,
        5,
        714,
    )

    def issues(*offers, **changes):
        return validate_proposal(
            snapshot, request, replace(proposal(snapshot, request, *offers), **changes)
        ).issues

    assert issues(laptop_discount, requirements_version=2) == ("proposal_version_mismatch",)
    assert issues(laptop_discount, laptop_discount) == ("duplicate_offer_sku",)
    assert issues(Offer("LAP-A", 1000, 66)) == ("cap_outside_sellable_inventory:LAP-A",)
    assert issues(Offer("LAP-A", 2000, 5)) == ("sku_margin_below_policy:LAP-A",)
    revised = request.model_copy(update={"excluded_skus": ("LAP-A",)})
    assert validate_proposal(
        snapshot, revised, proposal(snapshot, revised, laptop_discount)
    ).issues == ("sku_excluded:LAP-A",)
    revoked = replace(snapshot, policy=replace(snapshot.policy, valid_to=request.campaign_start))
    assert optimize_campaign(revoked, request)["issues"] == ["no_policy_for_campaign_window"]


def test_weighted_margin_is_checked_in_each_scenario_and_no_sales_fails(golden):
    snapshot, request = golden
    template = snapshot.products[0]
    high_margin = replace(
        template,
        sku="LAP-002",
        completed_units=14,
        list_price_cents=10_000,
        unit_cost_cents=5000,
        available_qty=1,
        key_sku=False,
    )
    low_margin = replace(
        high_margin,
        sku="LAP-003",
        completed_units=28,
        unit_cost_cents=9000,
        available_qty=20,
    )
    snapshot = replace(snapshot, products=(high_margin, low_margin))
    request = request.model_copy(update={"campaign_days": 1, "min_portfolio_margin_bps": 1750})
    validation = validate_proposal(snapshot, request, proposal(snapshot, request))
    assert [result.margin_bps for result in validation.scenarios] == [2000, 1800, 1667]
    assert validation.issues == ("portfolio_margin_failed:high",)
    empty = replace(snapshot, products=(replace(low_margin, available_qty=0),))
    assert validate_proposal(empty, request, proposal(empty, request)).issues == (
        "portfolio_margin_failed:low",
        "portfolio_margin_failed:base",
        "portfolio_margin_failed:high",
    )


def test_search_distinguishes_exhausted_domain_from_truncated_search(golden):
    snapshot, request = golden
    strict = request.model_copy(update={"min_portfolio_margin_bps": 10_000})
    assert optimize_campaign(snapshot, strict, beam_width=1)["status"] == "no_feasible_found"
    zero_budget = strict.model_copy(update={"budget_cents": 0})
    assert optimize_campaign(snapshot, zero_budget, beam_width=1)["status"] == "infeasible"


def test_zero_history_prior_and_safety_stock(golden):
    snapshot, request = golden
    sku = replace(snapshot.products[0], completed_units=0, available_qty=10, safety_qty=7)
    assert daily_demand(sku, 7, 0, 0) == 0
    assert daily_demand(sku, 7, 1, 0) == 1
    base = simulate_campaign(replace(snapshot, products=(sku,)), request, ())[1]
    assert (base.per_sku[0].regular_qty, base.unmet_demand_qty, base.ending_inventory) == (3, 4, 7)
    assert base.clearance_rate_bps is None
    assert any("先验" in warning for warning in base.warnings)


def test_identical_objectives_prefer_no_discount(golden):
    snapshot, request = golden
    sku = snapshot.products[1]
    sku = replace(sku, demand=replace(sku.demand, elasticity_bps=0))
    request = request.model_copy(update={"objective_weights_bps": {"balanced": (0, 0, 10_000)}})
    result = optimize_campaign(replace(snapshot, products=(sku,)), request)
    assert result["candidate_counts"][sku.sku] > 1
    assert result["strategies"]["balanced"]["proposal"]["items"] == []


def half_up(value):
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def reference_sale(sku, discount_pct, cap, multiplier):
    """Independent Decimal replay for the fixed seven-day sample with zero safety stock."""
    regular = Decimal(sku.completed_units) * Decimal(multiplier) / 7
    regular_daily = half_up(regular)
    promo_daily = half_up(regular * (1 + Decimal(discount_pct) / 50))
    reserve_per_unit = half_up(Decimal(sku.list_price_cents * discount_pct) / 100)
    inventory = sku.available_qty
    promotional = sold = potential = 0
    for _ in range(7):
        discount_demand = min(cap - promotional, promo_daily)
        list_demand = half_up(
            Decimal(regular_daily * (promo_daily - discount_demand)) / promo_daily
        )
        discounted = min(inventory, discount_demand)
        units = min(inventory, discounted + list_demand)
        inventory -= units
        potential += discount_demand + list_demand
        promotional += discounted
        sold += units
    revenue = sold * sku.list_price_cents - promotional * reserve_per_unit
    return revenue, revenue - sold * sku.unit_cost_cents, sold, potential


def reference_candidates(sku):
    for discount in (0, 5, 10, 15, 20):
        discounted_price = sku.list_price_cents - half_up(
            Decimal(sku.list_price_cents * discount) / 100
        )
        if (discounted_price - sku.unit_cost_cents) * 100 < discounted_price * 15:
            continue
        limit = min(
            sku.available_qty,
            reference_sale(replace(sku, available_qty=10_000), discount, 10_000, "1.2")[2],
        )
        caps = {1, (limit + 3) // 4, (limit + 1) // 2, limit} if discount else {0}
        for cap in caps:
            scenarios = [
                reference_sale(sku, discount, cap, factor) for factor in ("0.8", "1", "1.2")
            ]
            high = scenarios[-1]
            if sku.key_sku and (high[3] - high[2]) * 20 > high[3]:
                continue
            yield (
                cap * (sku.list_price_cents - discounted_price),
                scenarios,
                scenarios[1][2] if sku.overstock else 0,
            )


def test_golden_optimizer_against_independent_exhaustive_reference(golden):
    snapshot, request = golden
    result = optimize_campaign(snapshot, request)
    assert result == optimize_campaign(replace(snapshot, products=snapshot.products[::-1]), request)
    assert result["status"] == "feasible"
    assert any(row["sku"] == "LAP-A" and row["discount_bps"] == 1000 for row in result["conflicts"])
    baseline = [reference_sale(sku, 0, 0, "1") for sku in snapshot.products]
    baseline_revenue = sum(sale[0] for sale in baseline)
    baseline_profit = sum(sale[1] for sale in baseline)
    weights = {"growth": (60, 20, 20), "balanced": (35, 35, 30), "profit": (20, 65, 15)}
    best = dict.fromkeys(weights, Fraction(-1))
    for options in combinations(*(tuple(reference_candidates(sku)) for sku in snapshot.products)):
        if sum(option[0] for option in options) > request.budget_cents:
            continue
        revenues = [sum(option[1][i][0] for option in options) for i in range(3)]
        profits = [sum(option[1][i][1] for option in options) for i in range(3)]
        if any(
            profit * 100 < revenue * 15 for revenue, profit in zip(revenues, profits, strict=True)
        ):
            continue
        scores = (
            Fraction(revenues[1], baseline_revenue),
            Fraction(profits[1], baseline_profit),
            Fraction(sum(option[2] for option in options), 800),
        )
        for name, profile in weights.items():
            value = sum(weight * score / 100 for weight, score in zip(profile, scores, strict=True))
            best[name] = max(best[name], value)

    for name, strategy in result["strategies"].items():
        objective = strategy["objective"]
        actual = Fraction(objective["numerator"], objective["denominator"])
        gap = best[name] - actual
        assert 0 <= gap <= Fraction(1, 100)
        print(
            f"{name}: beam={float(actual):.8f}, exhaustive={float(best[name]):.8f}, "
            f"gap={float(gap):.8f}"
        )

    adjusted = request.model_copy(update={"objective_weights_bps": {"growth": (0, 0, 10_000)}})
    custom = optimize_campaign(snapshot, adjusted)
    assert custom["input_hash"] != result["input_hash"]
    assert custom["objective_scales"] == result["objective_scales"]
    assert custom["strategies"]["growth"]["weight_source"] == "request"


def test_m6_conflict_cites_frozen_observations_and_preserves_engine_choices(golden):
    from copy import deepcopy

    snapshot, request = golden
    decision = optimize_campaign(snapshot, request)
    original = deepcopy(decision["strategies"])
    reports = {
        "market": {
            "status": "ok",
            "report_id": "market-report",
            "facts": (
                {
                    "query_id": "market-query",
                    "items": [{"sku": "LAP-A", "quote_source_id": "fixture:LAP-A"}],
                },
                {
                    "query_id": "irrelevant",
                    "items": [{"sku": "LAP-A", "quote_source_id": "different"}],
                },
            ),
        },
        "supply": {
            "status": "ok",
            "report_id": "supply-report",
            "facts": (
                {"query_id": "supply-query", "items": [{"sku": "LAP-A", "available_qty": 65}]},
            ),
        },
        "business": {"status": "timeout", "limitations": ["研究超时。"]},
    }
    reconcile_research(decision, reports)
    conflict = next(
        item
        for item in decision["conflicts"]
        if item["sku"] == "LAP-A" and item["discount_bps"] == 1000 and item["promo_cap_qty"] == 65
    )
    assert conflict["unmet_demand_bps"] == 714
    assert conflict["resolution"] == {
        "action": "reject_market_match",
        "reason": "高需求情景的关键 SKU 缺货率超过上限。",
        "fallback_direction": "hold_regular_price",
        "market_evidence_id": "fixture:LAP-A",
        "market_research": [{"report_id": "market-report", "query_id": "market-query"}],
        "supply_research": [{"report_id": "supply-report", "query_id": "supply-query"}],
    }
    assert decision["strategies"] == original
    for strategy in decision["strategies"].values():
        assert strategy["validation"]["passed"]
        assert all(
            (row["sku"], row["discount_bps"], row["promo_cap_qty"]) != ("LAP-A", 1000, 65)
            for row in strategy["proposal"]["items"]
        )
    assert any("business-analyst" in warning for warning in decision["warnings"])

    policy_conflict = {"status": "needs_review", "conflicts": [{"doc_id": "conflicting-policy"}]}
    reconcile_research(policy_conflict, reports)
    assert policy_conflict["status"] == "needs_review"
    assert policy_conflict["conflicts"] == [{"doc_id": "conflicting-policy"}]

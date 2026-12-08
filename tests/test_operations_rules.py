from datetime import date

import pytest

from commercepilot.retail.agent import check_question
from commercepilot.retail.metrics import AnalysisScope, sku_indicators
from commercepilot.retail.promotions import PromotionRequest, allocate_discounts, calculate_price


def test_overstock_uses_exact_thresholds_and_distinguishes_missing_data():
    row = {
        "units": 80,
        "previous_units": 100,
        "available_qty": 160,
        "order_sessions": None,
        "sessions": None,
        "list_price_cents": 10000,
        "lowest_price_cents": None,
    }
    scope = AnalysisScope(days=30)
    metrics = sku_indicators(row, scope)
    assert metrics["candidate"] == "overstock"
    assert metrics["sales_change_bps"] == -2000
    assert metrics["inventory_days_tenths"] == 600
    assert metrics["conversion_bps"] is None
    assert metrics["price_index_bps"] is None
    assert sku_indicators({**row, "available_qty": 159}, scope)["candidate"] is None
    assert sku_indicators({**row, "units": 0}, scope)["candidate"] == "no_sales"
    assert sku_indicators({**row, "previous_units": 0}, scope)["sales_change_bps"] is None
    assert sku_indicators({**row, "available_qty": None}, scope)["candidate"] is None


def test_discount_rounding_and_integer_margin_budget_and_inventory():
    assert calculate_price(999, 500) == (949, 50)
    policy = {"prohibited_skus": ["KEY-002"], "sku_min_margin_bps": 1500}
    request = PromotionRequest(
        budget_cents=5_500,
        campaign_start=date(2026, 11, 5),
        campaign_days=7,
        discount_bps=1000,
        excluded_skus=["KEY-003"],
    )
    source = {
        "sku": "KEY-D",
        "title": "虚构键盘",
        "category": "keyboard",
        "list_price_cents": 10000,
        "unit_cost_cents": 7650,
        "available_qty": 8,
        "safety_qty": 2,
        "candidate": "overstock",
        "inventory_days_tenths": 600,
    }
    rows = [
        source,
        {**source, "sku": "KEY-002"},
        {**source, "sku": "KEY-003"},
        {**source, "sku": "KEY-004", "unit_cost_cents": 7651},
    ]
    result = allocate_discounts(rows, policy, request)
    assert len(result) == 1
    assert result[0]["sku"] == "KEY-D"
    assert result[0]["promo_cap_qty"] == 5
    assert result[0]["max_subsidy_cents"] == 5000
    assert result[0]["sku_margin_bps"] == 1500
    more_budget = request.model_copy(update={"budget_cents": 20000})
    assert allocate_discounts(rows, policy, more_budget)[0]["promo_cap_qty"] == 6
    stricter = request.model_copy(update={"min_sku_margin_bps": 1501})
    assert allocate_discounts(rows, policy, stricter) == []


def test_agent_request_routes_without_discarding_supported_constraints():
    analysis = check_question("最近7天MON-B 显示器的库存和竞品价")
    assert analysis.scope == AnalysisScope(category="monitor", sku="MON-B", days=7)
    promotion = check_question("键盘直降 5%，预算 2万元，单品毛利至少 25.5%，活动 3 天")
    assert promotion.promotion.budget_cents == 2_000_000
    assert promotion.promotion.discount_bps == 500
    assert promotion.promotion.min_sku_margin_bps == 2550
    assert promotion.promotion.campaign_days == 3
    with pytest.raises(ValueError, match="尚未接入"):
        check_question("做跨品类大促，整体毛利至少 20%")
    with pytest.raises(ValueError, match="排除"):
        check_question("键盘直降，排除 KEY-D，预算 2 万元")

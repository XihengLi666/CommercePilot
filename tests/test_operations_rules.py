from datetime import date

import pytest
from pydantic import ValidationError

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
    with pytest.raises(ValueError, match="大促预算"):
        check_question("做跨品类大促，整体毛利至少 20%")
    with pytest.raises(ValueError, match="排除"):
        check_question("键盘直降，排除 KEY-D，预算 2 万元")


def test_promotion_question_keeps_explicit_dates_and_duration_limit():
    intent = check_question(
        "最近30天的键盘积压直降 5.0%，预算不超过 20,000 元，"
        "开始日期 2026-11-05，活动最多 3 天"
    )
    assert intent.promotion.budget_cents == 2_000_000
    assert intent.promotion.discount_bps == 500
    assert intent.promotion.campaign_start == date(2026, 11, 5)
    assert intent.promotion.campaign_days == 3
    assert intent.scope.days == 30
    assert intent.defaults == ()


@pytest.mark.parametrize(
    ("message", "error", "match"),
    [
        ("键盘直降 5.5%，预算 2 万元", ValidationError, "discount_bps"),
        ("键盘直降 10%，预算 2 万元，不考虑 KEY-D", ValueError, "排除"),
        ("键盘直降 5% 或 10%，预算 2 万元", ValueError, "未能解析"),
        ("键盘直降，预算 2 万元，活动结束日 2026-11-05", ValueError, "未能解析"),
        ("键盘直降，预算 2 万元，活动截至 2026-11-05", ValueError, "未能解析"),
        ("键盘直降，预算 2 万元，活动至少 3 天", ValueError, "未能解析"),
        ("键盘直降，预算 2 万元，活动 3 天或 7 天", ValueError, "未能解析"),
        ("键盘直降，预算 2 万元或 3 万元", ValueError, "未能解析"),
        ("键盘直降，每件补贴不超过 10 元", ValueError, "未能解析"),
    ],
)
def test_promotion_question_clarifies_unhandled_constraints(message, error, match):
    with pytest.raises(error, match=match):
        check_question(message)


def test_grouped_budget_has_the_same_meaning_on_first_message_and_revision():
    from commercepilot.retail.workflow import natural_revision

    intent = check_question("键盘大促，预算350,000元，组合毛利至少12%")
    assert intent.campaign.budget_cents == 35_000_000
    for message in ("预算改为350,000元", "预算改为１，３５０，０００元"):
        intent = check_question(f"键盘大促，{message.replace('改为', '')}，组合毛利至少12%")
        revision = natural_revision(message, {"excluded_skus": []})
        assert revision.budget_cents == intent.campaign.budget_cents
    with pytest.raises(ValueError):
        natural_revision("预算改为350,00元", {"excluded_skus": []})

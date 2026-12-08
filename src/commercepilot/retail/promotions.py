from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from commercepilot.retail.database import connect
from commercepilot.retail.fixtures import SNAPSHOT_ID
from commercepilot.retail.metrics import AnalysisScope, Sku, active_policy, operating_metrics
from commercepilot.retail.pricing import calculate_price as calculate_price

DiscountBps = Literal[500, 1000, 1500, 2000]


class PromotionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: AnalysisScope = Field(default_factory=AnalysisScope)
    budget_cents: int = Field(ge=1, le=100_000_000_000)
    campaign_start: date
    campaign_days: int = Field(ge=1, le=366)
    discount_bps: DiscountBps
    min_sku_margin_bps: int | None = Field(default=None, ge=0, le=10_000)
    excluded_skus: list[Sku] = Field(default_factory=list, max_length=60)


def allocate_discounts(rows: list[dict], policy: dict, request: PromotionRequest) -> list[dict]:
    remaining = request.budget_cents
    blocked = set(policy["prohibited_skus"]) | set(request.excluded_skus)
    minimum_margin = max(policy["sku_min_margin_bps"], request.min_sku_margin_bps or 0)
    options = sorted(
        (row for row in rows if row["candidate"]),
        key=lambda row: (
            row["candidate"] == "no_sales",
            -(row["inventory_days_tenths"] or 0),
            row["sku"],
        ),
    )
    items = []
    for row in options:
        if row["sku"] in blocked:
            continue
        price, discount = calculate_price(row["list_price_cents"], request.discount_bps)
        if price <= 0 or discount <= 0:
            continue
        unit_profit = price - row["unit_cost_cents"]
        if unit_profit * 10_000 < price * minimum_margin:
            continue
        cap = min(row["available_qty"] - row["safety_qty"], remaining // discount)
        if cap <= 0:
            continue
        subsidy = cap * discount
        remaining -= subsidy
        items.append(
            {
                "sku": row["sku"],
                "title": row["title"],
                "category": row["category"],
                "candidate": row["candidate"],
                "list_price_cents": row["list_price_cents"],
                "promo_price_cents": price,
                "promo_cap_qty": cap,
                "subsidy_per_unit_cents": discount,
                "max_subsidy_cents": subsidy,
                "sku_margin_bps": unit_profit * 10_000 // price,
            }
        )
    return items


def preview_promotion(dsn: str, request: PromotionRequest, snapshot_id: str = SNAPSHOT_ID) -> dict:
    metrics = operating_metrics(dsn, request.scope, snapshot_id)
    start = request.campaign_start
    duration = timedelta(days=request.campaign_days)
    if start > date.max - duration:
        raise ValueError("活动结束日超出支持范围。")
    end = start + duration
    with connect(dsn) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        policy = active_policy(conn, metrics["snapshot_id"], start, end)
    if start < metrics["as_of"]:
        raise ValueError("活动开始日不能早于经营快照。")
    if policy and request.campaign_days > policy["max_campaign_days"]:
        raise ValueError(f"活动天数超出政策上限 {policy['max_campaign_days']} 天。")
    items = allocate_discounts(metrics["skus"], policy, request) if policy else []
    total = sum(item["max_subsidy_cents"] for item in items)
    return {
        "query_id": metrics["query_id"],
        "snapshot_id": metrics["snapshot_id"],
        "fixture_version": metrics["fixture_version"],
        "as_of": metrics["as_of"],
        "status": "needs_review" if policy is None else ("draft" if items else "no_eligible_items"),
        "policy": policy,
        "effective_min_sku_margin_bps": (
            max(policy["sku_min_margin_bps"], request.min_sku_margin_bps or 0) if policy else None
        ),
        "input": request.model_dump(),
        "items": items,
        "max_subsidy_cents": total,
        "remaining_budget_cents": request.budget_cents - total,
        "assumptions": [
            "模拟草稿。补贴按最大优惠数量全额兑换计算，仅含商品直降。",
            "可促销数量已扣除安全库存，在途到货不计入。",
            "本次校验单品毛利和预算，组合毛利与缺货情景在大促模拟阶段计算。",
        ],
    }

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from commercepilot.retail.database import connect, read_snapshot
from commercepilot.retail.fixtures import SNAPSHOT_ID

Category = Literal["laptop", "monitor", "phone", "keyboard"]
Sku = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Z]{3}-[A-Z0-9]{1,5}$"),
]


class AnalysisScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Category | None = None
    sku: Sku | None = None
    days: int = Field(default=30, ge=1, le=90)
    sales_drop_bps: int = Field(default=2000, ge=0, le=10000)
    min_inventory_days: int = Field(default=60, ge=1, le=3650)
    competitor_max_age: int = Field(default=7, ge=0, le=90)


SKU_METRICS_SQL = """
WITH sales AS (
    SELECT i.sku,
           SUM(i.quantity) FILTER (WHERE o.completed_at >= %(start_at)s) AS units,
           SUM(i.quantity) FILTER (WHERE o.completed_at < %(start_at)s) AS previous_units,
           SUM(i.quantity::bigint * i.paid_unit_cents)
               FILTER (WHERE o.completed_at >= %(start_at)s) AS revenue_cents,
           SUM(i.quantity::bigint * (i.paid_unit_cents - i.cost_unit_cents))
               FILTER (WHERE o.completed_at >= %(start_at)s) AS gross_profit_cents
    FROM business.orders o JOIN business.order_items i USING (snapshot_id, order_id)
    WHERE o.snapshot_id = %(snapshot_id)s AND o.status = 'completed'
      AND o.completed_at >= %(previous_start_at)s AND o.completed_at < %(end_at)s
    GROUP BY i.sku
), traffic AS (
    SELECT sku, SUM(sessions) AS sessions, SUM(order_sessions) AS order_sessions
    FROM business.traffic_daily
    WHERE snapshot_id = %(snapshot_id)s AND date >= %(start)s AND date < %(end)s
    GROUP BY sku
), latest_quotes AS (
    SELECT DISTINCT ON (matched_sku, competitor_id)
           matched_sku, spec_match, price_cents, observed_at, source_id
    FROM business.competitor_prices
    WHERE snapshot_id = %(snapshot_id)s AND currency = 'CNY'
      AND observed_at BETWEEN %(oldest_quote)s AND %(as_of)s
    ORDER BY matched_sku, competitor_id, observed_at DESC
), market AS (
    SELECT DISTINCT ON (matched_sku) matched_sku, price_cents AS lowest_price_cents,
           observed_at AS quote_observed_at, source_id AS quote_source_id,
           count(*) OVER (PARTITION BY matched_sku) AS comparable_quotes
    FROM latest_quotes WHERE spec_match
    ORDER BY matched_sku, price_cents, observed_at DESC, source_id
)
SELECT p.sku, p.title, p.category, p.list_price_cents, p.unit_cost_cents,
       COALESCE(s.units, 0) AS units, COALESCE(s.previous_units, 0) AS previous_units,
       COALESCE(s.revenue_cents, 0) AS revenue_cents,
       COALESCE(s.gross_profit_cents, 0) AS gross_profit_cents,
       inv.available_qty, inv.safety_qty, inv.snapshot_at AS inventory_date,
       tr.sessions, tr.order_sessions, m.lowest_price_cents, m.quote_observed_at, m.quote_source_id,
       COALESCE(m.comparable_quotes, 0) AS comparable_quotes
FROM business.products p
LEFT JOIN sales s USING (sku)
LEFT JOIN traffic tr USING (sku)
LEFT JOIN market m ON m.matched_sku = p.sku
LEFT JOIN LATERAL (
    SELECT available_qty, safety_qty, snapshot_at
    FROM business.inventory_snapshots
    WHERE snapshot_id = p.snapshot_id AND sku = p.sku AND snapshot_at <= %(as_of)s
    ORDER BY snapshot_at DESC LIMIT 1
) inv ON true
WHERE p.snapshot_id = %(snapshot_id)s AND p.active
  AND p.category = COALESCE(%(category)s, p.category)
  AND p.sku = COALESCE(%(sku)s, p.sku)
ORDER BY p.sku
"""

TREND_SQL = """
SELECT (o.completed_at AT TIME ZONE 'Asia/Shanghai')::date AS day,
       SUM(i.quantity) AS units,
       SUM(i.quantity::bigint * i.paid_unit_cents) AS revenue_cents
FROM business.orders o
JOIN business.order_items i USING (snapshot_id, order_id)
JOIN business.products p USING (snapshot_id, sku)
WHERE o.snapshot_id = %(snapshot_id)s AND o.status = 'completed'
  AND o.completed_at >= %(start_at)s AND o.completed_at < %(end_at)s
  AND p.active AND p.category = COALESCE(%(category)s, p.category)
  AND p.sku = COALESCE(%(sku)s, p.sku)
GROUP BY day
ORDER BY day
"""


def _ratio(numerator: int, denominator: int | None, scale: int) -> int | None:
    if not denominator:
        return None
    result = Decimal(numerator * scale) / denominator
    return int(result.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _sale_bounds(as_of: date, days: int) -> dict:
    # 以 Asia/Shanghai 午夜切出本期和等长前期，统一用左闭右开的窗口匹配成交时间。
    end = as_of + timedelta(days=1)
    start = end - timedelta(days=days)
    previous_start = start - timedelta(days=days)
    return {
        "start": start,
        "end": end,
        "previous_start": previous_start,
        "start_at": f"{start}T00:00:00+08:00",
        "end_at": f"{end}T00:00:00+08:00",
        "previous_start_at": f"{previous_start}T00:00:00+08:00",
    }


def sku_metrics_params(scope: AnalysisScope, snapshot_id: str, as_of: date) -> dict:
    return {
        **_sale_bounds(as_of, scope.days),
        "snapshot_id": snapshot_id,
        "as_of": as_of,
        "category": scope.category,
        "sku": scope.sku,
        "oldest_quote": as_of - timedelta(days=scope.competitor_max_age),
    }


def sku_indicators(row: dict, scope: AnalysisScope) -> dict:
    units, previous, available = row["units"], row["previous_units"], row["available_qty"]
    candidate = None
    if available and units == 0:
        candidate = "no_sales"
    elif (
        available
        and previous
        and units
        and (previous - units) * 10_000 >= previous * scope.sales_drop_bps
        and available * scope.days >= units * scope.min_inventory_days
    ):
        candidate = "overstock"
    return {
        **row,
        "sales_change_bps": _ratio(units - previous, previous, 10_000),
        "inventory_days_tenths": (
            None if available is None else _ratio(available * scope.days, units, 10)
        ),
        "conversion_bps": _ratio(row["order_sessions"] or 0, row["sessions"], 10_000),
        "price_index_bps": _ratio(row["list_price_cents"], row["lowest_price_cents"], 10_000),
        "candidate": candidate,
    }


def active_policy(conn, snapshot_id: str, start: date, end: date) -> dict | None:
    return conn.execute(
        """
        SELECT policy_id, version, valid_from, valid_to, sku_min_margin_bps,
               prohibited_skus, max_campaign_days
        FROM business.policy_rules
        WHERE snapshot_id = %s AND policy_id = 'retail-promotion'
          AND valid_from <= %s AND (valid_to IS NULL OR valid_to >= %s)
        ORDER BY version DESC LIMIT 1
        """,
        (snapshot_id, start, end),
    ).fetchone()


def operating_metrics(dsn: str, scope: AnalysisScope, snapshot_id: str = SNAPSHOT_ID) -> dict:
    with connect(dsn) as conn:
        # Both periods, the inventory snapshot, and the active policy use one database view.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        snapshot = read_snapshot(conn, snapshot_id)
        as_of = snapshot["as_of"]
        params = sku_metrics_params(scope, snapshot_id, as_of)
        rows = [sku_indicators(row, scope) for row in conn.execute(SKU_METRICS_SQL, params)]
        if scope.sku and not rows:
            raise LookupError("快照内找不到匹配的 SKU。")
        daily = {row["day"]: row for row in conn.execute(TREND_SQL, params)}
        policy = active_policy(conn, snapshot_id, as_of, as_of + timedelta(days=1))
    series = [
        daily.get(day, {"day": day, "units": 0, "revenue_cents": 0})
        for day in (params["start"] + timedelta(days=offset) for offset in range(scope.days))
    ]
    totals = {
        name: sum(row[name] for row in rows)
        for name in (
            "units",
            "previous_units",
            "revenue_cents",
            "gross_profit_cents",
        )
    }
    stock = [row["available_qty"] for row in rows if row["available_qty"] is not None]
    sessions = sum(row["sessions"] or 0 for row in rows)
    totals.update(
        available_qty=sum(stock) if stock else None,
        stock_coverage_skus=len(stock),
        skus=len(rows),
        margin_bps=_ratio(totals["gross_profit_cents"], totals["revenue_cents"], 10_000),
        sales_change_bps=_ratio(
            totals["units"] - totals["previous_units"], totals["previous_units"], 10_000
        ),
        conversion_bps=_ratio(sum(row["order_sessions"] or 0 for row in rows), sessions, 10_000),
    )
    return {
        "query_id": uuid4(),
        "snapshot_id": snapshot_id,
        "fixture_version": snapshot["fixture_version"],
        "as_of": as_of,
        "synthetic": True,
        "scope": scope.model_dump(),
        "totals": totals,
        "skus": rows,
        "series": series,
        "policy": policy,
        "window": {key: params[key] for key in ("start", "end", "previous_start")},
    }

from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

SEED = 20261208
AS_OF = date(2026, 10, 31)
HISTORY_DAYS = 180
VERSION = "retail-v1"
SNAPSHOT_ID = f"{VERSION}-{AS_OF}"
COMPONENT_VERSIONS = {"catalog": 1, "inventory": 1, "market": 1, "policy": 1, "demand": 1}
CHANNELS = ("organic", "paid")
COMPETITORS = ("星湾商城", "青屿数码", "岚桥电器")
CATEGORIES = {
    "laptop": ("LAP", "笔记本", 450_000, {"ram_gb": 16, "screen_inches": 14}),
    "monitor": ("MON", "显示器", 100_000, {"screen_inches": 27, "refresh_hz": 120}),
    "phone": ("PHO", "手机", 280_000, {"storage_gb": 256, "screen_inches": 6.5}),
    "keyboard": ("KEY", "键盘", 28_000, {"keys": 87, "switch_type": "linear"}),
}
GOLDEN = {
    "laptop": ("LAP-A", 500_000, 380_000, 65, 460_000),
    "monitor": ("MON-B", 100_000, 65_000, 300, 85_000),
    "phone": ("PHO-C", 300_000, 240_000, 120, 295_000),
    "keyboard": ("KEY-D", 30_000, 18_000, 500, 27_000),
}
NO_SALES_SKU = "KEY-015"
TABLE_COLUMNS = {
    "products": "sku category title model_spec list_price_cents unit_cost_cents active version",
    "inventory_snapshots": "sku snapshot_at available_qty safety_qty version",
    "orders": "order_id order_date completed_at status channel session_id",
    "order_items": "order_id line_id sku quantity paid_unit_cents cost_unit_cents",
    "traffic_daily": "date sku channel sessions impressions clicks cart_sessions order_sessions",
    "promotion_history": (
        "campaign_id sku start_at end_at discount_cents cap_qty redeemed_qty observed_sales note"
    ),
    "purchase_orders": "po_id sku expected_arrival qty status observed_at version",
    "competitor_prices": (
        "competitor_id matched_sku spec_match observed_at price_cents currency source_id"
    ),
    "policy_rules": (
        "policy_id version valid_from valid_to sku_min_margin_bps prohibited_skus max_campaign_days"
    ),
    "knowledge_documents": "doc_id version domain title body effective_at checksum source_uri",
    "demand_model_configs": (
        "version category seasonal_factor_bps elasticity_assumption_bps "
        "scenario_multipliers checksum"
    ),
}


def content_hash(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode()
    return sha256(encoded).hexdigest()


@dataclass(frozen=True)
class Product:
    sku: str
    category: str
    title: str
    spec: dict
    price: int
    cost: int
    stock: int
    competitor_price: int


@dataclass
class HistoricalPromotion:
    campaign_id: str
    sku: str
    start: date
    end: date
    discount: int
    cap: int
    redeemed: int = 0
    observed_sales: int = 0


def _products(rng: random.Random) -> list[Product]:
    products = []
    for category, (prefix, label, reference_price, spec) in CATEGORIES.items():
        sku, price, cost, stock, competitor_price = GOLDEN[category]
        products.append(
            Product(
                sku, category, f"星栈 {sku} {label}", spec, price, cost, stock, competitor_price
            )
        )
        for index in range(2, 16):
            sku = f"{prefix}-{index:03}"
            price = reference_price * rng.randrange(75, 161) // 100
            cost = price * rng.randrange(53, 87) // 100
            products.append(
                Product(
                    sku,
                    category,
                    f"星栈 {sku} {label}",
                    {**spec, "model": sku},
                    price,
                    cost,
                    rng.randrange(30, 230),
                    price * rng.randrange(79, 124) // 100,
                )
            )
    return products


def _history(rng: random.Random, products: list[Product]) -> dict[str, list[tuple]]:
    start = AS_OF - timedelta(days=HISTORY_DAYS - 1)
    eligible = [product for product in products if product.sku != NO_SALES_SKU]
    promotions = {}
    for index, product in enumerate(rng.sample(eligible, 24)):
        campaign_start = start + timedelta(days=12 + index * 6)
        promotions[product.sku] = HistoricalPromotion(
            campaign_id=f"history-{index + 1:03}",
            sku=product.sku,
            start=campaign_start,
            end=campaign_start + timedelta(days=7),
            discount=product.price * rng.choice((5, 10, 15)) // 100,
            cap=rng.randrange(12, 44),
        )
    earlier = [6 if product.sku in {"MON-B", "KEY-D"} else 2 for product in eligible]
    recent = [1 if product.sku in {"MON-B", "KEY-D"} else 2 for product in eligible]
    orders, items, traffic = [], [], []
    for offset in range(HISTORY_DAYS):
        day = start + timedelta(days=offset)
        completions: Counter[tuple[str, str]] = Counter()
        for product in rng.choices(
            eligible,
            weights=recent if offset >= HISTORY_DAYS - 30 else earlier,
            k=rng.randrange(37, 57),
        ):
            order_id = f"order-{len(orders) + 1:06}"
            status = rng.choices(("completed", "cancelled", "pending"), weights=(90, 7, 3))[0]
            channel = rng.choice(CHANNELS)
            completed = f"{day}T12:00:00+08:00" if status == "completed" else None
            quantity = rng.choice((1, 1, 1, 2, 3))
            unit_price = product.price
            promotion = promotions.get(product.sku)
            if status == "completed":
                completions[(product.sku, channel)] += 1
                if promotion and promotion.start <= day < promotion.end:
                    if quantity <= promotion.cap - promotion.redeemed:
                        promotion.redeemed += quantity
                        unit_price -= promotion.discount
                    promotion.observed_sales += quantity
            orders.append((order_id, day, completed, status, channel, f"session-{order_id}"))
            items.append((order_id, 1, product.sku, quantity, unit_price, product.cost))
        for product in products:
            for channel in CHANNELS:
                completed = completions[(product.sku, channel)]
                sessions = completed + rng.randrange(8, 125)
                carts = rng.randint(completed, min(sessions, completed + 12))
                traffic.append(
                    (
                        day,
                        product.sku,
                        channel,
                        sessions,
                        sessions * rng.randrange(2, 6),
                        sessions,
                        carts,
                        completed,
                    )
                )
    return {
        "orders": orders,
        "order_items": items,
        "traffic_daily": traffic,
        "promotion_history": [
            (
                p.campaign_id,
                p.sku,
                p.start,
                p.end,
                p.discount,
                p.cap,
                p.redeemed,
                p.observed_sales,
                "固定种子模拟活动",
            )
            for p in promotions.values()
        ],
    }


def _inventory(rng: random.Random, products: list[Product]) -> list[tuple]:
    observations = []
    for product in products:
        for days_ago in (60, 28, 0):
            qty = product.stock if days_ago == 0 else max(5, product.stock + rng.randint(-40, 55))
            observations.append((product.sku, AS_OF - timedelta(days=days_ago), qty, qty // 10, 1))
    return observations


def _market(rng: random.Random, products: list[Product]) -> list[tuple]:
    observations = []
    for product in products:
        for index, competitor in enumerate(COMPETITORS, 1):
            for age in (15, 3, 0):
                if product.sku == NO_SALES_SKU and age < 15:
                    continue
                price = product.competitor_price * rng.randint(96, 105) // 100
                if (product.sku, index, age) == ("LAP-A", 1, 0):
                    price = product.competitor_price
                observations.append(
                    (
                        competitor,
                        product.sku,
                        index != 3 or age > 0,
                        AS_OF - timedelta(days=age),
                        price,
                        "CNY",
                        f"market-{index}-{product.sku}-{age}",
                    )
                )
    return observations


def _documents(directory: Path) -> list[tuple]:
    docs = []
    for path in sorted(directory.glob("*.md")):
        content = path.read_text(encoding="utf-8")
        title, _, body = content.partition("\n")
        domain, _, _ = path.stem.partition("__")
        docs.append(
            (
                path.stem,
                1,
                domain,
                title.removeprefix("# "),
                body.strip(),
                AS_OF,
                sha256(content.encode()).hexdigest(),
                f"fixture://retail/knowledge/{path.name}",
            )
        )
    if not docs:
        raise ValueError(f"No retail knowledge fixtures in {directory}")
    return docs


def _demand_configs() -> list[tuple]:
    configs = []
    for category in CATEGORIES:
        multipliers = {"low": 8000, "base": 10000, "high": 12000}
        values = (1, category, 10000, 20000, multipliers)
        configs.append((*values, content_hash(values)))
    return configs


def build_fixture(directory: Path = Path("fixtures/retail")) -> dict[str, list[tuple]]:
    rng = random.Random(SEED)
    products = _products(rng)
    return {
        "products": [
            (p.sku, p.category, p.title, p.spec, p.price, p.cost, True, 1) for p in products
        ],
        "inventory_snapshots": _inventory(rng, products),
        **_history(rng, products),
        "purchase_orders": [
            (
                f"po-{index:03}",
                p.sku,
                AS_OF + timedelta(days=2 + index % 8),
                rng.randrange(10, 50),
                "planned" if index % 2 else "confirmed",
                AS_OF,
                1,
            )
            for index, p in enumerate(products[::3], 1)
        ],
        "competitor_prices": _market(rng, products),
        "policy_rules": [
            (
                "retail-promotion",
                1,
                AS_OF - timedelta(days=90),
                None,
                1500,
                ["PHO-015"],
                14,
            )
        ],
        "knowledge_documents": _documents(directory / "knowledge"),
        "demand_model_configs": _demand_configs(),
    }

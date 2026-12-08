import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from commercepilot.retail.fixtures import (
    AS_OF,
    COMPETITORS,
    HISTORY_DAYS,
    NO_SALES_SKU,
    TABLE_COLUMNS,
    build_fixture,
    content_hash,
)


def test_retail_fixture_versions_and_coverage():
    fixture = build_fixture()
    assert set(fixture) == set(TABLE_COLUMNS)
    assert content_hash(fixture) == content_hash(build_fixture())
    assert Counter(row[1] for row in fixture["products"]) == {
        "laptop": 15,
        "monitor": 15,
        "phone": 15,
        "keyboard": 15,
    }
    dates = {row[1] for row in fixture["orders"]}
    assert len(dates) == HISTORY_DAYS
    assert min(dates) == AS_OF - timedelta(days=179) and max(dates) == AS_OF
    assert 5_000 <= len(fixture["orders"]) <= 20_000
    assert {row[0] for row in fixture["competitor_prices"]} == set(COMPETITORS)
    assert len(fixture["promotion_history"]) == 24
    assert len(fixture["knowledge_documents"]) == 20


def test_completed_orders_are_consistent_with_attributed_sessions():
    fixture = build_fixture()
    items = {row[0]: row for row in fixture["order_items"]}
    completed = [row for row in fixture["orders"] if row[3] == "completed"]
    assert len({row[5] for row in completed}) == len(completed)
    expected = Counter((row[1], items[row[0]][2], row[4]) for row in completed)
    actual = {row[:3]: row[7] for row in fixture["traffic_daily"] if row[7]}
    assert actual == expected
    assert not any(row[2] == NO_SALES_SKU for row in items.values())
    assert any(row[0] == NO_SALES_SKU and row[2] > 0 for row in fixture["inventory_snapshots"])


def test_retail_golden_fixture_has_independent_reference_inputs():
    golden = json.loads(Path("fixtures/retail/golden_small.json").read_text(encoding="utf-8"))
    assert golden["synthetic"] and golden["campaign_days"] == 7
    assert {row["sku"] for row in golden["products"]} == {"LAP-A", "MON-B", "PHO-C", "KEY-D"}
    assert golden["scenario_multipliers_bps"] == {"low": 8000, "base": 10000, "high": 12000}

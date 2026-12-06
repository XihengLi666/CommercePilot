import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from commercepilot.api import create_app
from commercepilot.catalog import load_fixtures
from commercepilot.config import Settings

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture
def client(tmp_path):
    settings = Settings(public_fixtures=FIXTURES / "public", history_path=tmp_path / "test.sqlite3")
    with TestClient(create_app(settings)) as client:
        yield client


def test_offline_health_and_catalog(client):
    assert client.get("/health").json() == {
        "status": "ok",
        "storage": "fixtures",
        "products": 30,
        "knowledge_documents": 12,
    }
    assert "采购工作台" in client.get("/").text
    assert client.get("/openapi.json").status_code == 200

    products = client.get("/catalog/products", params={"limit": 3}).json()
    assert [p["sku"] for p in products] == ["AI-001", "AI-002", "AI-003"]
    assert all(p["synthetic"] for p in products)
    assert client.get("/catalog/products/AI-001").json() == products[0]
    assert {"unit_price_cents", "lead_days", "available_qty"}.isdisjoint(products[0])
    assert client.get("/catalog/products/MISSING").status_code == 404
    assert client.get("/catalog/products/suppliers").status_code == 404
    assert client.get("/catalog/products", params={"limit": 101}).status_code == 422


def test_fixture_load_is_repeatable():
    public = FIXTURES / "public"
    first = load_fixtures(public)
    assert load_fixtures(public) == first
    assert len({document.checksum for document in first.documents}) == 12
    assert all(document.synthetic for document in first.documents)


@pytest.mark.parametrize(
    ("supplier_id", "skus", "total", "delivery"),
    [
        ("A", ["DEV-001", "AI-001"], 2_850_000, 10),
        ("A", ["DEV-001", "AI-002"], 2_890_000, 6),
        ("B", ["DEV-002", "AI-003"], 2_960_000, 5),
    ],
)
def test_golden_inventory_fixture(supplier_id, skus, total, delivery):
    scenario = json.loads((FIXTURES / "scenarios/golden.json").read_text())
    supplier = json.loads((FIXTURES / f"suppliers/{supplier_id}.json").read_text())
    catalog = {item.sku: item for item in load_fixtures(FIXTURES / "public").products}
    inventory = {row["sku"]: row for row in supplier["inventory"]}
    assert supplier["synthetic"] and supplier["supplier_id"] == supplier_id
    assert supplier["region"] == scenario["region"]
    count = sum(group["quantity"] for group in scenario["groups"])
    assert count < supplier["rule"]["discount_threshold"]

    subtotal = 0
    for sku, group in zip(skus, scenario["groups"], strict=True):
        product = catalog[sku]
        stock = inventory[sku]
        assert stock["available_qty"] >= group["quantity"]
        assert product.ram_gb >= group["min_ram_gb"]
        if group["cuda_required"]:
            assert product.cuda and product.vram_gb >= group["min_vram_gb"]
        subtotal += stock["unit_price_cents"] * group["quantity"]

    assert subtotal + supplier["rule"]["shipping_cents"] == total
    assert max(inventory[sku]["lead_days"] for sku in skus) == delivery
    if supplier_id == "A" and skus[-1] == "AI-002":
        assert skus[-1] in supplier["substitutes"]["AI-001"]

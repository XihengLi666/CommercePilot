from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from commercepilot.api import create_app
from commercepilot.config import Settings

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    history_path = tmp_path_factory.mktemp("agent") / "test.sqlite3"
    with TestClient(
        create_app(Settings(public_fixtures=PUBLIC, history_path=history_path))
    ) as test_client:
        yield test_client


def ask(client, message):
    response = client.post("/agent/ask", json={"message": message})
    assert response.status_code == 200
    return response.json()


def test_agent_and_page_available(client):
    assert client.get("/agent/status").json() == {"mode": "demo"}
    page = client.get("/")
    assert page.status_code == 200
    assert "/assets/workspace.js" in page.text
    assert client.get("/assets/workspace.js").status_code == 200
    assert client.get("/assets/workspace.css").status_code == 200


def test_budget_filters_catalog_reference_prices(client):
    result = ask(client, "3,000 元以内适合编程的笔记本")
    assert result["mode"] == "demo" and result["tool"] == "search_products"
    assert result["products"][0]["product"]["ram_gb"] >= 16
    assert all(item["product"]["category"] == "laptop" for item in result["products"])
    assert all(item["reference_price_cents"] <= 300_000 for item in result["products"])
    assert ask(client, "2898.99 元以内的笔记本")["products"]
    assert ask(client, "低于 2399 元的笔记本")["products"] == []
    priced_to_limit = ask(client, "2399 元以内的笔记本")["products"]
    assert [item["product"]["sku"] for item in priced_to_limit] == ["NB-004"]


def test_explicit_sku_uses_real_catalog_entry(client):
    result = ask(client, "ai-001 的显存和 XX-999 的显存是多少？")
    assert result["tool"] == "get_products"
    assert [item["product"]["sku"] for item in result["products"]] == ["AI-001"]
    assert "12 GB 独立显存" in result["answer"]
    assert result["missing_skus"] == ["XX-999"]
    assert ask(client, "AI-001 有 16 GB 显存吗？")["products"] == []


def test_cuda_and_memory_are_hard_filters(client):
    result = ask(client, "支持 CUDA、至少 32GB 内存和 12 GB 显存的工作站，1.2 万元以内")
    assert result["tool"] == "search_products"
    assert {item["product"]["sku"] for item in result["products"]} == {
        "AI-001",
        "AI-002",
        "AI-003",
    }
    excluded = ask(client, "不支持 CUDA，显存至少 16 GB 的工作站")
    assert {item["product"]["sku"] for item in excluded["products"]} == {"AI-007"}


@pytest.mark.parametrize(
    "message", ["你好", "采购4台设备，7天到货", "预算 2000 到 3000 元的笔记本"]
)
def test_missing_or_unsupported_requirements_are_clarified(client, message):
    result = ask(client, message)
    assert result["tool"] is None
    assert result["products"] == []


def test_request_text_validation(client):
    assert client.post("/agent/ask", json={"message": "   "}).status_code == 422
    assert client.post("/agent/ask", json={"message": "a" * 501}).status_code == 422

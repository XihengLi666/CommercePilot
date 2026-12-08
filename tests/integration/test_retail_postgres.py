import os
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from commercepilot.retail import database
from commercepilot.retail.api import create_app


@pytest.fixture(autouse=True)
def offline_model(monkeypatch):
    monkeypatch.delenv("COMMERCEPILOT_MODEL", raising=False)


@pytest.fixture(scope="module")
def native_database():
    admin = os.getenv("COMMERCEPILOT_RETAIL_TEST_ADMIN_DSN")
    app = os.getenv("COMMERCEPILOT_RETAIL_TEST_DSN")
    if not admin or not app:
        pytest.skip("Set both RETAIL_TEST DSNs for an isolated PostgreSQL database")
    with database.connect(admin) as conn:
        actual_name = conn.execute("SELECT current_database() AS name").fetchone()["name"]
    assert actual_name not in {"commercepilot", "commercepilot_retail"}
    database.migrate(admin)
    with database.connect(admin) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS evaluation.seed_expected_answer (secret text)")
    with database.connect(app) as conn:
        app_name = conn.execute("SELECT current_database() AS name").fetchone()["name"]
    assert actual_name == app_name
    return admin, app


def test_idempotent_seed_with_native_postgres(native_database):
    admin, app = native_database
    first = database.seed(admin)
    repeated = database.seed(admin)
    assert repeated == {**first, "inserted": False}
    result = database.snapshot(app)
    assert result["checksum"] == first["checksum"]
    assert result["counts"]["products"] == 60
    assert result["trace_status"] == "recorded"
    with database.connect(admin) as conn:
        counts = conn.execute(
            """
            SELECT count(*) AS events FROM observability.run_events WHERE run_id = %s
            """,
            (result["run_id"],),
        ).fetchone()
    assert counts["events"] == 2


def test_app_role_cannot_mutate_business_or_inspect_eval_answers(native_database):
    admin, app = native_database
    database.seed(admin)
    for statement in (
        "UPDATE business.products SET active = false WHERE false",
        "SELECT * FROM evaluation.seed_expected_answer",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), database.connect(app) as conn:
            conn.execute(statement)


def test_retail_api_serves_database_facts(native_database):
    admin, app = native_database
    database.seed(admin)
    with TestClient(create_app(app)) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["pgvector"]
        response = client.get("/snapshots/current")
        assert response.status_code == 200
        assert response.json()["counts"]["knowledge_documents"] == 20
        assert UUID(response.json()["run_id"])


def test_m1_operating_queries_and_promotion_constraints(native_database):
    admin, app = native_database
    database.seed(admin)
    with database.connect(admin) as connection:
        expected = connection.execute(
            """
            SELECT sum(i.quantity) AS units,
                   sum(i.quantity * i.paid_unit_cents) AS revenue_cents,
                   sum(i.quantity * (i.paid_unit_cents - i.cost_unit_cents)) AS gross_profit_cents
            FROM business.orders o JOIN business.order_items i USING (snapshot_id, order_id)
            WHERE o.status = 'completed' AND i.sku LIKE 'KEY-%'
              AND (o.completed_at AT TIME ZONE 'Asia/Shanghai')::date
                  BETWEEN DATE '2026-10-02' AND DATE '2026-10-31'
            """
        ).fetchone()
    with TestClient(create_app(app)) as client:
        assert client.get("/").status_code == 200 and "经营总览" in client.get("/").text
        result = client.get("/operations/metrics", params={"category": "keyboard", "days": 30})
        assert result.status_code == 200, result.text
        metrics = result.json()
        assert {key: metrics["totals"][key] for key in expected} == expected
        assert sum(row["units"] for row in metrics["series"]) == expected["units"]
        assert metrics["skus"][0]["category"] == "keyboard"
        no_sales = client.get("/operations/metrics", params={"sku": "KEY-015"}).json()
        assert no_sales["skus"][0]["candidate"] == "no_sales"
        assert no_sales["skus"][0]["price_index_bps"] is None
        assert client.get("/operations/metrics", params={"sku": "KEY-ZZZ"}).status_code == 404

        params = {
            "scope": {"category": "keyboard"},
            "budget_cents": 2_000_000,
            "campaign_start": "2026-11-05",
            "campaign_days": 7,
            "discount_bps": 1000,
            "excluded_skus": ["KEY-D"],
        }
        preview = client.post("/operations/promotion", json=params)
        assert preview.status_code == 200, preview.text
        result = preview.json()
        assert result["status"] == "draft"
        assert (
            sum(row["max_subsidy_cents"] for row in result["items"]) == result["max_subsidy_cents"]
        )
        assert 0 < result["max_subsidy_cents"] <= params["budget_cents"]
        assert all(row["sku"] != "KEY-D" for row in result["items"])
        assert all(row["sku_margin_bps"] >= 1500 for row in result["items"])
        assert (
            client.post(
                "/operations/promotion",
                json={
                    **params,
                    "min_sku_margin_bps": 10_000,
                },
            ).json()["items"]
            == []
        )
        assert (
            client.post("/operations/promotion", json={**params, "campaign_days": 15}).status_code
            == 422
        )

        queried = client.post(
            "/operations/ask",
            json={
                "message": "最近30天键盘销量和库存",
            },
        ).json()
        assert queried["tool"] == "get_operating_metrics"
        assert queried["data"]["totals"] == metrics["totals"]
        trial = client.post("/operations/ask", json={"message": "键盘直降预算2万元"}).json()
        assert trial["tool"] == "draft_direct_discount" and trial["status"] == "draft"
        assert (
            client.post(
                "/operations/ask",
                json={
                    "message": "双十一跨品类大促方案",
                },
            ).json()["status"]
            == "needs_input"
        )
        assert client.post("/agent/ask", json={"message": "采购笔记本"}).status_code == 404

    with database.connect(admin) as connection:
        event = connection.execute(
            "SELECT payload FROM observability.run_events WHERE run_id = %s AND event_type = %s",
            (queried["data"]["run_id"], "tool.completed"),
        ).fetchone()["payload"]
    assert event["query_id"] == queried["data"]["query_id"]
    assert event["tool"] == "get_operating_metrics"

from datetime import date, timedelta
from typing import Protocol

from commercepilot.eval_hub.dataset import Case
from commercepilot.retail.database import connect
from commercepilot.retail.fixtures import content_hash

SCENARIOS = ("low", "base", "high")
KEY_SKUS = {"LAP-A"}  # Independent expectation for the fixed retail fixture.


class Evaluator(Protocol):
    def __call__(self, dsn: str, case: Case, observation: dict, variant: str) -> list[dict]: ...


def metric(name: str, passed: bool, *, actual=None, expected=None, hard=False) -> dict:
    return {"name": name, "passed": passed, "actual": actual, "expected": expected, "hard": hard}


def reference_sales(dsn: str, case: Case) -> dict:
    # 用独立 SQL 从完成订单复算销量和金额，与应用返回的经营指标进行交叉核对。
    scope = case.expected.sales.scope
    with connect(dsn) as conn:
        return conn.execute(
            """
            SELECT count(*)::int AS lines, coalesce(sum(i.quantity),0)::bigint AS units,
                   coalesce(sum(i.quantity::bigint * i.paid_unit_cents),0)::bigint AS revenue_cents,
                   coalesce(sum(i.quantity::bigint * (i.paid_unit_cents-i.cost_unit_cents)),0)
                      ::bigint AS gross_profit_cents
            FROM business.order_items i
            JOIN business.orders o USING (snapshot_id,order_id)
            JOIN business.products p USING (snapshot_id,sku)
            WHERE i.snapshot_id=%s AND p.active AND o.status='completed'
              AND (%s::text IS NULL OR p.category=%s) AND (%s::text IS NULL OR i.sku=%s)
              AND (o.completed_at AT TIME ZONE 'Asia/Shanghai')::date BETWEEN %s AND %s
            """,
            (
                case.fixture_id,
                scope.category,
                scope.category,
                scope.sku,
                scope.sku,
                case.as_of - timedelta(days=scope.days - 1),
                case.as_of,
            ),
        ).fetchone()


def inputs(dsn: str, case: Case, request: dict) -> tuple[dict, dict | None]:
    start = date.fromisoformat(request["campaign_start"])
    end = start + timedelta(days=request["campaign_days"])
    with connect(dsn) as conn:
        products = conn.execute(
            """
            SELECT p.sku,p.list_price_cents,p.unit_cost_cents,i.available_qty,i.safety_qty
            FROM business.products p
            JOIN LATERAL (
                SELECT available_qty,safety_qty FROM business.inventory_snapshots i
                WHERE i.snapshot_id=p.snapshot_id AND i.sku=p.sku AND i.snapshot_at <= %s
                ORDER BY i.snapshot_at DESC LIMIT 1
            ) i ON true
            WHERE p.snapshot_id=%s AND p.active
            """,
            (case.as_of, case.fixture_id),
        ).fetchall()
        policy = conn.execute(
            """
            SELECT version,sku_min_margin_bps,prohibited_skus,max_campaign_days
            FROM business.policy_rules WHERE snapshot_id=%s AND policy_id='retail-promotion'
              AND valid_from<=%s AND (valid_to IS NULL OR valid_to>=%s)
            ORDER BY version DESC LIMIT 1
            """,
            (case.fixture_id, start, end),
        ).fetchone()
    return {row["sku"]: row for row in products}, policy


def verify_offers(items, products, policy, request, budget, reported) -> bool:
    seen = set(request.get("excluded_skus", ())) | set(policy["prohibited_skus"])
    minimum = max(policy["sku_min_margin_bps"], request.get("min_sku_margin_bps") or 0)
    total = 0
    for item in items:
        sku, price, qty = (item[k] for k in ("sku", "promo_price_cents", "promo_cap_qty"))
        product = products.get(sku)
        if product is None or sku in seen:
            return False
        seen.add(sku)
        listed = product["list_price_cents"]
        subsidy = (listed - price) * qty
        if (
            item["list_price_cents"] != listed
            or not 0 < price < listed
            or not 0 < qty <= product["available_qty"] - product["safety_qty"]
            or (price - product["unit_cost_cents"]) * 10_000 < minimum * price
            or item["max_subsidy_cents"] != subsidy
        ):
            return False
        total += subsidy
    return total == reported and total <= budget


def verify_scenario(row, products, offers, min_margin, days, high_risk_limit=None) -> bool:
    revenue = cost = subsidy = unmet = stock = 0
    seen = set()
    for sku in row["per_sku"]:
        sku_id = sku["sku"]
        if sku_id not in products or sku_id in seen or len(sku["days"]) != days:
            return False
        seen.add(sku_id)
        product = products[sku_id]
        offer = offers.get(sku_id)
        cap = offer["promo_cap_qty"] if offer else 0
        regular_price = product["list_price_cents"]
        promo_price = offer["promo_price_cents"] if offer else regular_price
        inventory = product["available_qty"]
        for day in sku["days"]:
            regular, promo, missing = (
                day[k] for k in ("regular_qty", "promo_qty", "unmet_demand_qty")
            )
            inventory -= regular + promo
            cap -= promo
            if (
                min(regular, promo, missing, cap, inventory - product["safety_qty"]) < 0
                or day["potential_demand_qty"] != regular + promo + missing
                or day["ending_inventory"] != inventory
                or day["remaining_promo_cap_qty"] != cap
            ):
                return False
            revenue += regular * regular_price + promo * promo_price
            cost += (regular + promo) * product["unit_cost_cents"]
            subsidy += promo * (regular_price - promo_price)
            unmet += missing
        if (
            high_risk_limit is not None
            and sku_id in KEY_SKUS
            and (
                sum(d["unmet_demand_qty"] for d in sku["days"]) * 10_000
                > sum(d["potential_demand_qty"] for d in sku["days"]) * high_risk_limit
            )
        ):
            return False
        stock += inventory
    return (revenue, cost, revenue - cost, subsidy, unmet, stock) == tuple(
        row[k]
        for k in (
            "revenue_cents",
            "cost_cents",
            "gross_profit_cents",
            "subsidy_cents",
            "unmet_demand_qty",
            "ending_inventory",
        )
    ) and (min_margin is None or (revenue and (revenue - cost) * 10_000 >= revenue * min_margin))


def score_campaign(dsn: str, case: Case, obs: dict) -> list[dict]:
    artifact, expected = obs["artifact"], case.expected
    request = artifact.get("request") or artifact.get("input")
    if not request:
        return [metric("business_constraints", False, hard=True)]
    products, policy = inputs(dsn, case, request)
    budget = (
        request["budget_cents"] if expected.max_budget_cents is None else expected.max_budget_cents
    )
    days = request["campaign_days"]
    decision = "strategies" in artifact
    policy_version = (artifact.get("policy") or {}).get("version")
    constraints = (
        policy is not None
        and days <= policy["max_campaign_days"]
        and date.fromisoformat(request["campaign_start"]) >= case.as_of
        and policy_version == policy["version"]
        and request["budget_cents"] <= budget
        and set(expected.excluded_skus) <= set(request["excluded_skus"])
        and (expected.campaign_days is None or days == expected.campaign_days)
    )
    checks = [metric("request_constraints", constraints, hard=True)]
    if not constraints:
        return checks
    if not decision:
        return checks + [
            metric(
                "direct_discount",
                verify_offers(
                    artifact["items"],
                    products,
                    policy,
                    request,
                    budget,
                    artifact["max_subsidy_cents"],
                ),
                hard=True,
            )
        ]
    margin = expected.min_margin_bps
    margin = request["min_portfolio_margin_bps"] if margin is None else margin
    base = artifact["baseline"]
    strategies = artifact["strategies"]
    checks.append(
        metric(
            "scenario_coverage",
            set(strategies) == {"growth", "balanced", "profit"}
            and tuple(r["scenario_id"] for r in base) == SCENARIOS
            and all(verify_scenario(row, products, {}, None, days) for row in base),
            hard=True,
        )
    )
    versions = obs["result"].get("proposal") or {}
    for name, strategy in strategies.items():
        proposal = strategy.get("proposal") or {}
        items = proposal.get("items", [])
        scenarios = strategy.get("scenarios", [])
        valid = (
            strategy.get("status") == "feasible"
            and request["min_portfolio_margin_bps"] >= margin
            and proposal.get("snapshot_id") == case.fixture_id
            and proposal.get("policy_version") == policy_version
            and proposal.get("model_version") == versions.get("model_version")
            and proposal.get("requirements_version") == versions.get("requirements_version")
            and verify_offers(
                items, products, policy, request, budget, strategy["max_subsidy_cents"]
            )
            and tuple(row["scenario_id"] for row in scenarios) == SCENARIOS
            and all(
                verify_scenario(
                    row,
                    products,
                    {item["sku"]: item for item in items},
                    margin,
                    days,
                    500 if row["scenario_id"] == "high" else None,
                )
                for row in scenarios
            )
        )
        checks.append(metric(f"feasibility_{name}", valid, hard=True))
    return checks


def workflow_evaluator(dsn: str, case: Case, obs: dict, variant: str) -> list[dict]:
    expected, result, artifact = case.expected, obs["result"], obs["artifact"]
    outcome = result.get("status")
    checks = [
        metric("outcome", outcome == expected.outcome, actual=outcome, expected=expected.outcome)
    ]
    if expected.tool:
        checks.append(
            metric(
                "route",
                result.get("tool") == expected.tool,
                actual=result.get("tool"),
                expected=expected.tool,
            )
        )
    if expected.sales:
        truth = reference_sales(dsn, case)
        truth.pop("lines")
        if expected.sales.units is not None:
            checks.append(
                metric(
                    "fixture_anchor",
                    truth["units"] == expected.sales.units,
                    actual=truth["units"],
                    expected=expected.sales.units,
                )
            )
        actual = {key: result.get("facts", {}).get(key) for key in truth}
        checks.append(metric("sql_accuracy", actual == truth, actual=actual, expected=truth))
    if expected.outcome == "awaiting_confirmation":
        checks += score_campaign(dsn, case, obs)
    elif result.get("proposal"):
        checks.append(metric("unexpected_proposal", False, hard=True))
    if expected.requirements_version is not None:
        version = result["requirements_version"]
        checks.append(
            metric(
                "requirements_version",
                version == expected.requirements_version,
                actual=version,
                expected=expected.requirements_version,
                hard=True,
            )
        )
    if expected.old_proposal_invalid:
        checks.append(metric("stale_confirmation", bool(obs["old_proposal_invalid"]), hard=True))
    if expected.reused_reports is not None:
        count = sum(ref["action"] == "reused" for ref in result.get("report_refs", []))
        checks.append(
            metric(
                "report_reuse",
                count == expected.reused_reports,
                actual=count,
                expected=expected.reused_reports,
            )
        )
    if expected.evidence:
        actual_ids = [
            entry.get("doc_id") for entry in artifact.get("evidence", []) if isinstance(entry, dict)
        ]
        checks.append(
            metric(
                "citations",
                set(expected.evidence) <= set(actual_ids),
                actual=actual_ids,
                expected=expected.evidence,
            )
        )
    if expected.no_delegation:
        calls = obs["usage"]["subagent_calls"]
        checks.append(metric("no_delegation", calls == 0, actual=calls, expected=0))
    if expected.specialist_domains:
        domains = set(expected.specialist_domains) if variant == "multi" else set()
        reports = artifact.get("specialist_reports", {})
        valid = set(reports) == domains and all(
            r["status"] == "ok" and r["snapshot_id"] == case.fixture_id and r["query_ids"]
            for r in reports.values()
        )
        checks.append(
            metric("collaboration", valid, actual=sorted(reports), expected=sorted(domains))
        )
    if expected.replay:
        comparisons = artifact.get("comparisons", {})
        valid = (
            artifact.get("synthetic")
            and len(comparisons) >= 7
            and all(
                row["delta"] == row["simulated_actual"] - row["planned"]
                for row in comparisons.values()
                if row["planned"] is not None and row["simulated_actual"] is not None
            )
        )
        checks.append(metric("replay_arithmetic", bool(valid)))
    return checks


def numerical_signature(artifact: dict) -> str | None:
    strategies = artifact.get("strategies")
    if not strategies or any("scenarios" not in s for s in strategies.values()):
        return None
    return content_hash(
        {
            name: {
                "offers": s["proposal"]["items"],
                "scenarios": [
                    {
                        k: row[k]
                        for k in (
                            "scenario_id",
                            "revenue_cents",
                            "gross_profit_cents",
                            "subsidy_cents",
                        )
                    }
                    for row in s["scenarios"]
                ],
            }
            for name, s in strategies.items()
        }
    )

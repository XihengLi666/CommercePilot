from datetime import UTC, datetime

from commercepilot.retail.database import connect, read_snapshot, record_run
from commercepilot.retail.decision import optimize_campaign
from commercepilot.retail.decision_models import (
    SCENARIOS,
    CampaignRequest,
    DemandConfig,
    Policy,
    Product,
    Quote,
    Snapshot,
)
from commercepilot.retail.metrics import (
    SKU_METRICS_SQL,
    AnalysisScope,
    sku_indicators,
    sku_metrics_params,
)

KEY_SKUS = frozenset({"LAP-A"})


def _product(row: dict, config: dict) -> Product:
    if row["available_qty"] is None:
        raise ValueError(f"缺少 SKU {row['sku']} 的冻结库存。")
    multipliers = config["scenario_multipliers"]
    if set(multipliers) != set(SCENARIOS):
        raise ValueError(f"类目 {row['category']} 的需求情景配置不完整。")
    return Product(
        sku=row["sku"],
        category=row["category"],
        list_price_cents=row["list_price_cents"],
        unit_cost_cents=row["unit_cost_cents"],
        available_qty=row["available_qty"],
        safety_qty=row["safety_qty"],
        completed_units=row["units"],
        overstock=row["candidate"] in {"overstock", "no_sales"},
        key_sku=row["sku"] in KEY_SKUS,
        inventory_date=row["inventory_date"],
        demand=DemandConfig(
            config["seasonal_factor_bps"],
            config["elasticity_assumption_bps"],
            (multipliers["low"], multipliers["base"], multipliers["high"]),
        ),
        quote=Quote(row["quote_source_id"], row["quote_observed_at"], row["lowest_price_cents"])
        if row["quote_source_id"]
        else None,
    )


def load_campaign_snapshot(dsn: str, snapshot_id: str, request: CampaignRequest) -> Snapshot:
    scope = AnalysisScope(days=request.lookback_days)
    with connect(dsn) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        metadata = read_snapshot(conn, snapshot_id)
        if metadata["as_of"] != request.as_of:
            raise ValueError("请求 as_of 与冻结快照不一致。")
        model_version = metadata["component_versions"]["demand"]
        configs = {
            row["category"]: row
            for row in conn.execute(
                """
                SELECT category, seasonal_factor_bps, elasticity_assumption_bps,
                       scenario_multipliers
                FROM business.demand_model_configs WHERE snapshot_id = %s AND version = %s
                """,
                (snapshot_id, model_version),
            )
        }
        if missing := set(request.categories) - configs.keys():
            raise ValueError(f"冻结快照缺少需求配置 {', '.join(sorted(missing))}。")
        products = tuple(
            _product(sku_indicators(row, scope), configs[row["category"]])
            for row in conn.execute(
                SKU_METRICS_SQL, sku_metrics_params(scope, snapshot_id, request.as_of)
            )
            if row["category"] in request.categories
        )
        policy = conn.execute(
            """
            SELECT policy_id, version, valid_from, valid_to, sku_min_margin_bps,
                   prohibited_skus, max_campaign_days
            FROM business.policy_rules
            WHERE snapshot_id = %s AND policy_id = 'retail-promotion'
              AND version <= %s
              AND valid_from < %s AND (valid_to IS NULL OR valid_to > %s)
            ORDER BY version DESC LIMIT 1
            """,
            (
                snapshot_id, metadata["component_versions"]["policy"],
                request.campaign_end, request.campaign_start,
            ),
        ).fetchone()
    if policy:
        policy["prohibited_skus"] = tuple(sorted(policy["prohibited_skus"]))
    return Snapshot(
        snapshot_id,
        metadata["fixture_version"],
        request.as_of,
        request.lookback_days,
        model_version,
        products,
        Policy(**policy) if policy else None,
    )


def run_campaign(dsn: str, snapshot_id: str, request: CampaignRequest) -> dict:
    started = datetime.now(UTC)
    snapshot = load_campaign_snapshot(dsn, snapshot_id, request)
    result = optimize_campaign(snapshot, request)
    trace = record_run(
        dsn,
        "retail.campaign",
        started,
        result,
        (
            (
                "decision.completed",
                {
                    "input_hash": result["input_hash"],
                    "engine_version": result["engine_version"],
                    "model_version": snapshot.model_version,
                    "requirements_version": request.requirements_version,
                    "status": result["status"],
                    "strategy_statuses": {
                        name: entry["status"] for name, entry in result["strategies"].items()
                    },
                },
            ),
        ),
    )
    return {**result, **trace}

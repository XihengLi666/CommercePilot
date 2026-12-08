from dataclasses import asdict
from random import Random

from commercepilot.retail.campaign import load_campaign_snapshot
from commercepilot.retail.decision import optimize_campaign
from commercepilot.retail.decision_models import CampaignRequest, Offer
from commercepilot.retail.fixtures import content_hash
from commercepilot.retail.simulation import simulate_campaign

REPLAY_SEED = 20261209
KPI_FIELDS = (
    "revenue_cents",
    "gross_profit_cents",
    "margin_bps",
    "subsidy_cents",
    "clearance_rate_bps",
    "unmet_demand_qty",
    "ending_inventory",
)


def review_campaign(dsn: str, snapshot_id: str, request: CampaignRequest) -> dict:
    snapshot = load_campaign_snapshot(dsn, snapshot_id, request)
    run = optimize_campaign(snapshot, request)
    strategy = run["strategies"].get(request.objective_profile, {})
    if strategy.get("status") != "feasible":
        return {"status": run["status"], "warnings": ["当前输入没有通过校验的可复盘方案。"]}

    # This workload is generated independently of offer prices, search scores and results.
    key = content_hash((REPLAY_SEED, snapshot_id, request.campaign_start, request.campaign_days))
    random = Random(int(key, 16))
    factors = tuple(random.choice((6000, 8500, 11500, 15000)) for _ in range(request.campaign_days))
    offers = tuple(
        Offer(item["sku"], item["discount_bps"], item["promo_cap_qty"])
        for item in strategy["proposal"]["items"]
    )
    planned = strategy["scenarios"][1]
    executed = asdict(simulate_campaign(snapshot, request, offers, daily_factors_bps=factors)[1])
    differences = {}
    for field in KPI_FIELDS:
        before, after = planned[field], executed[field]
        differences[field] = {
            "planned": before,
            "simulated_actual": after,
            "delta": after - before if before is not None and after is not None else None,
        }
    return {
        "status": "ok",
        "synthetic": True,
        "snapshot_id": snapshot_id,
        "plan_input_hash": run["input_hash"],
        "requirements_version": request.requirements_version,
        "profile": request.objective_profile,
        "replay_seed": REPLAY_SEED,
        "daily_demand_factors_bps": factors,
        "comparisons": differences,
        "planned": planned,
        "simulated_actual": executed,
        "warnings": ["复盘实际值由隔离的固定种子离线需求重放生成。差异来自模拟需求变化。"],
    }

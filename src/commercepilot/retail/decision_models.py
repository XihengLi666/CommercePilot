from dataclasses import dataclass
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

BPS = 10_000
ENGINE_VERSION = "retail-decision-v1"
SCENARIOS = ("low", "base", "high")
DISCOUNT_TIERS = (0, 500, 1000, 1500, 2000)
CATEGORIES = ("laptop", "monitor", "phone", "keyboard")
Category = Literal["laptop", "monitor", "phone", "keyboard"]
Profile = Literal["growth", "balanced", "profit"]
Weight = Annotated[int, Field(ge=0, le=BPS)]
Weights = tuple[Weight, Weight, Weight]
SkuCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Z]{3}-[A-Z0-9]{1,5}$"),
]
DEFAULT_WEIGHTS: dict[Profile, Weights] = {
    "growth": (6000, 2000, 2000),
    "balanced": (3500, 3500, 3000),
    "profit": (2000, 6500, 1500),
}


class CampaignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(default="campaign_001", min_length=1, max_length=100)
    requirements_version: int = Field(default=1, ge=1)
    as_of: date
    campaign_start: date
    campaign_days: int = Field(ge=1, le=90)
    categories: tuple[Category, ...] = Field(default=CATEGORIES, min_length=1)
    lookback_days: int = Field(default=30, ge=1, le=90)
    budget_cents: int = Field(ge=0, le=100_000_000_000)
    min_portfolio_margin_bps: int = Field(ge=0, le=BPS)
    excluded_skus: tuple[SkuCode, ...] = ()
    objective_profile: Profile = "balanced"
    objective_weights_bps: dict[Profile, Weights] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_campaign(self):
        if self.campaign_start < self.as_of:
            raise ValueError("活动开始日不能早于经营快照。")
        if self.campaign_start > date.max - timedelta(days=self.campaign_days):
            raise ValueError("活动结束日超出支持范围。")
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("活动类别不能重复。")
        if any(sum(weights) != BPS for weights in self.objective_weights_bps.values()):
            raise ValueError("每种策略的权重合计应为 10000 基点。")
        return self

    @property
    def campaign_end(self) -> date:
        return self.campaign_start + timedelta(days=self.campaign_days)


@dataclass(frozen=True)
class DemandConfig:
    seasonal_factor_bps: int
    elasticity_bps: int
    multipliers_bps: tuple[int, int, int]
    zero_history_daily_bps: int = 5000


@dataclass(frozen=True)
class Quote:
    source_id: str
    observed_at: date
    price_cents: int


@dataclass(frozen=True)
class Product:
    sku: str
    category: str
    list_price_cents: int
    unit_cost_cents: int
    available_qty: int
    safety_qty: int
    completed_units: int
    overstock: bool
    key_sku: bool
    inventory_date: date
    demand: DemandConfig
    quote: Quote | None = None

    @property
    def sellable_qty(self) -> int:
        return self.available_qty - self.safety_qty


@dataclass(frozen=True)
class Policy:
    policy_id: str
    version: int
    valid_from: date
    valid_to: date | None
    sku_min_margin_bps: int
    prohibited_skus: tuple[str, ...]
    max_campaign_days: int

    def covers(self, request: CampaignRequest) -> bool:
        return self.valid_from <= request.campaign_start and (
            self.valid_to is None or request.campaign_end <= self.valid_to
        )


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: str
    fixture_version: str
    as_of: date
    lookback_days: int
    model_version: int
    products: tuple[Product, ...]
    policy: Policy | None
    max_key_sku_unmet_bps: int = 500


@dataclass(frozen=True, order=True)
class Offer:
    sku: str
    discount_bps: int
    promo_cap_qty: int


@dataclass(frozen=True)
class Proposal:
    request_id: str
    snapshot_id: str
    requirements_version: int
    policy_version: int
    model_version: int
    items: tuple[Offer, ...]

from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from commercepilot.retail.decision_models import CampaignRequest, Category, Profile, SkuCode


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Revision(StrictModel):
    expected_requirements_version: int | None = Field(default=None, ge=1)
    budget_cents: int | None = Field(default=None, ge=0, le=100_000_000_000)
    excluded_skus: tuple[SkuCode, ...] | None = Field(default=None, max_length=60)
    min_portfolio_margin_bps: int | None = Field(default=None, ge=0, le=10_000)
    objective_profile: Profile | None = None
    refresh_snapshot: bool = False


class ThreadMessage(StrictModel):
    message_id: UUID = Field(default_factory=uuid4)
    message: str | None = Field(default=None, min_length=1, max_length=500)
    model: str | None = Field(default=None, min_length=1, max_length=200)
    requirements: CampaignRequest | None = None
    revision: Revision | None = None

    @model_validator(mode="after")
    def validate_input(self):
        if (
            sum(value is not None for value in (self.message, self.requirements, self.revision))
            != 1
        ):
            raise ValueError("请提供消息、大促需求或修订中的一种。")
        if self.message is not None and not self.message.strip():
            raise ValueError("消息不能为空。")
        return self


class Confirmation(StrictModel):
    proposal_id: UUID
    requirements_version: int = Field(ge=1)
    approved: bool = True


PreferenceKey = Literal["category", "objective_profile", "report_format", "primary_metric"]


class PreferencesPatch(StrictModel):
    category: Category | None = None
    objective_profile: Profile | None = None
    report_format: Literal["summary", "detailed"] | None = None
    primary_metric: Literal["revenue", "gross_profit", "inventory"] | None = None
    source_message_id: UUID = Field(default_factory=uuid4)


BearerToken = Annotated[str, Field(min_length=32, max_length=128)]


class WorkflowConflict(ValueError):
    pass


class RunFeedback(StrictModel):
    rating: int = Field(ge=1, le=5)
    note: str = Field(default="", max_length=500)

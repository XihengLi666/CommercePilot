from asyncio import Semaphore
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import uuid4

from commercepilot.retail.decision_models import CampaignRequest
from commercepilot.retail.research_contracts import ResearchRole, eligible_roles

if TYPE_CHECKING:
    from commercepilot.retail.harness import HarnessRun


@dataclass
class Delegation:
    dsn: str
    snapshot_id: str
    owner: str | None
    request: CampaignRequest
    harness: "HarnessRun"
    spans: list[dict]
    reports: dict[str, dict]
    slots: Semaphore = field(default_factory=lambda: Semaphore(2))
    dispatched: set[str] = field(default_factory=set)
    active: int = 0

    @property
    def pending(self) -> dict[str, ResearchRole]:
        return {
            role.name: role
            for role in eligible_roles(self.request)
            if role.domain not in self.reports and role.name not in self.dispatched
        }

    @contextmanager
    def dispatch(self, role: ResearchRole, tool_id: str):
        self.dispatched.add(role.name)
        task = ResearchTask(self, role, str(uuid4()), tool_id)
        token = ACTIVE_TASK.set(task)
        try:
            yield task
        finally:
            ACTIVE_TASK.reset(token)


@dataclass(frozen=True)
class ResearchTask:
    coordinator: Delegation
    role: ResearchRole
    task_id: str
    tool_id: str

    @property
    def scope(self) -> dict:
        request = self.coordinator.request
        return {
            "categories": list(request.categories),
            "as_of": request.as_of.isoformat(),
            "lookback_days": request.lookback_days,
            "snapshot_id": self.coordinator.snapshot_id,
        }

    @property
    def event_fields(self) -> dict:
        return {
            "task_id": self.task_id,
            "parent_tool_call_id": self.tool_id,
            "domain": self.role.domain,
            "snapshot_id": self.coordinator.snapshot_id,
        }


ACTIVE_TASK: ContextVar[ResearchTask] = ContextVar("commercepilot_research_task")

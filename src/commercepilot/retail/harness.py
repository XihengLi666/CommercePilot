import os
from dataclasses import asdict, dataclass, field, replace
from importlib.resources import files
from time import perf_counter
from typing import Literal
from uuid import uuid4

from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import StateBackend
from deepagents.backends.utils import create_file_data
from langchain.agents.middleware import TodoListMiddleware, dynamic_prompt
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.types import Command

from commercepilot.retail.fixtures import content_hash
from commercepilot.retail.research_contracts import BY_NAME

AgentVariant = Literal["baseline", "deep_single", "multi"]
AGENT_VARIANTS = ("baseline", "deep_single", "multi")
SKILL_PATH = "/skills/promotion-planning/SKILL.md"
SKILL_VERSION = "1.0.0"
HISTORY_REPORT = "/reports/promotion_history.json"
POLICY_REPORT = "/reports/promotion_policy.json"
REPORT_LIMIT = 24_000
DELEGATION = frozenset(
    {"task", "start_async_task", "check_async_task", "list_async_tasks", "cancel_async_task"}
)
HISTORY_TOOL = "research_promotion_history"
POLICY_TOOL = "research_promotion_policy"
DEEP_PROMPT = (
    "你是模拟电商的单运营 Agent。输入的业务约束由应用锁定。"
    "经营问答、直降、复盘直接调用对应工具。规划大促时先调用 write_todos 拟定计划，"
    f"再调用 read_file 读取 {SKILL_PATH}。然后分别调用 {HISTORY_TOOL} 和 {POLICY_TOOL}，"
    f"读取一份生成的报告，优先核对 {POLICY_REPORT}，"
    "最后调用 plan_campaign，提交由这些证据支持的候选方向。先完成前置步骤再调用后续工具。"
    "只使用返回的证据，不自行生成价格、金额或优惠额度。"
)


MULTI_PROMPT = (
    "当 task 可见时，必须先调用 task 分派当前列出的研究角色。"
    "每个角色调用一次，尽量在同一个回复中并行发出所有待处理调用。"
    "主 Agent 负责促销规划和政策校验。供应风险优先于跟价机会，确定性引擎负责方案数值。"
)
PENDING_ROLES = "Pending research roles: "


@dataclass(frozen=True)
class HarnessLimits:
    model_calls: int = 8
    tool_calls: int = 14
    mcp_calls: int = 3
    input_tokens: int = 30_000
    output_tokens: int = 2_400
    per_call_output_tokens: int = 400
    wall_seconds: float = 45.0
    max_cost_micros: int | None = None
    price_micros_per_million_tokens: tuple[int, int] | None = None

    def __post_init__(self):
        if (
            min(
                self.model_calls,
                self.tool_calls,
                self.mcp_calls,
                self.input_tokens,
                self.output_tokens,
                self.per_call_output_tokens,
                self.wall_seconds,
            )
            <= 0
        ):
            raise ValueError("Harness 限制必须为正数。")
        if self.max_cost_micros is not None and (
            self.max_cost_micros < 0 or self.price_micros_per_million_tokens is None
        ):
            raise ValueError("费用上限需要同时配置输入和输出 token 的单位价格。")
        if self.price_micros_per_million_tokens and min(self.price_micros_per_million_tokens) < 0:
            raise ValueError("token 单价须为非负整数。")

    @classmethod
    def from_env(cls, *, multi=False):
        cap = os.getenv("COMMERCEPILOT_MAX_MODEL_COST_CNY_MICROS")
        input_price = os.getenv("COMMERCEPILOT_INPUT_PRICE_CNY_MICROS_PER_MILLION")
        output_price = os.getenv("COMMERCEPILOT_OUTPUT_PRICE_CNY_MICROS_PER_MILLION")
        if (input_price is None) != (output_price is None):
            raise ValueError("请同时配置模型输入和输出单价。")
        prices = (int(input_price), int(output_price)) if input_price is not None else None
        limits = cls(
            max_cost_micros=int(cap) if cap is not None else None,
            price_micros_per_million_tokens=prices,
        )

        if multi:
            return replace(
                limits,
                model_calls=24,
                tool_calls=36,
                mcp_calls=12,
                input_tokens=85_000,
                output_tokens=8_000,
                wall_seconds=95,
            )
        return limits

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> int | None:
        if self.price_micros_per_million_tokens is None:
            return None
        input_price, output_price = self.price_micros_per_million_tokens
        return (input_tokens * input_price + output_tokens * output_price + 999_999) // 1_000_000


class HarnessStop(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass
class HarnessRun:
    variant: AgentVariant
    limits: HarnessLimits
    events: list[dict] = field(default_factory=list)
    visible_tools: set[str] = field(default_factory=set)
    loaded_files: set[str] = field(default_factory=set)
    report_files: dict[str, dict] = field(default_factory=dict)
    research: dict = field(default_factory=dict)
    todos: list[dict] = field(default_factory=list)
    model_calls: int = 0
    tool_calls: int = 0
    mcp_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reported_usage_calls: int = 0
    input_reserved: int = 0
    output_reserved: int = 0
    usage_by_actor: dict[str, dict] = field(default_factory=dict)
    started: float = field(default_factory=perf_counter)
    peak_research_parallelism: int = 0

    def note(self, event: str, **payload) -> None:
        self.events.append({"event": event, **payload})

    def consume_tool(self) -> None:
        if self.tool_calls >= self.limits.tool_calls:
            raise HarnessStop("TOOL_CALL_LIMIT", "本次运行达到工具调用上限。")
        self.tool_calls += 1

    def consume_mcp(self) -> None:
        if self.mcp_calls >= self.limits.mcp_calls:
            raise HarnessStop("MCP_CALL_LIMIT", "本次运行达到 MCP 调用上限。")
        self.mcp_calls += 1

    def report(self) -> dict:
        cost = self.limits.estimate_cost(self.input_tokens, self.output_tokens)
        return {
            "variant": self.variant,
            "limits": asdict(self.limits),
            "model_calls": self.model_calls,
            "tool_calls": self.tool_calls,
            "mcp_calls": self.mcp_calls,
            "subagent_calls": sum(
                event["event"] == "tool.executed" and event.get("tool") in DELEGATION
                for event in self.events
            ),
            "peak_research_parallelism": self.peak_research_parallelism,
            "tokens": {
                "input": self.input_tokens,
                "output": self.output_tokens,
                "reported_usage_calls": self.reported_usage_calls,
                "estimated_usage_calls": self.model_calls - self.reported_usage_calls,
            },
            "cost": {"status": "unknown"}
            if cost is None
            else {"status": "estimated", "cny_micros": cost},
            "usage_by_actor": self.usage_by_actor,
            "duration_ms": round((perf_counter() - self.started) * 1000, 3),
            "visible_tools": sorted(self.visible_tools),
            "loaded_files": sorted(self.loaded_files),
            "report_files": self.report_files,
            "todos": self.todos,
            "events": self.events,
        }


def promotion_skill() -> str:
    return (
        files("commercepilot.retail")
        .joinpath("skills/promotion-planning/SKILL.md")
        .read_text(encoding="utf-8")
    )


def pinned_baseline_prompt(prompt: str):
    @dynamic_prompt
    def system_prompt(request):
        context = request.runtime.context
        if context.intent.tool_name == "plan_campaign":
            skill = promotion_skill()
            if not context.harness.loaded_files:
                context.harness.loaded_files.add(SKILL_PATH)
                context.harness.note(
                    "skill.loaded",
                    skill="promotion_planning",
                    version=SKILL_VERSION,
                    path=SKILL_PATH,
                    sha256=content_hash(skill),
                    method="pinned",
                )
            return f"{prompt}\n\n{skill}"
        return prompt

    return system_prompt


def _campaign_tools(run: HarnessRun, delegation) -> set[str]:
    # 大促按计划、技能、主 Agent 取证和按需研究推进。每轮只开放当前阶段允许调用的工具。
    if not run.todos:
        return {"write_todos"}
    if SKILL_PATH not in run.loaded_files:
        return {"read_file"}
    uncollected = {
        tool
        for domain, tool in (
            ("historical_promotions", HISTORY_TOOL),
            ("policy_evidence", POLICY_TOOL),
        )
        if domain not in run.research
    }
    if uncollected:
        if run.variant == "multi":
            return {HISTORY_TOOL if HISTORY_TOOL in uncollected else POLICY_TOOL}
        return uncollected
    if not ({HISTORY_REPORT, POLICY_REPORT} & run.loaded_files):
        return {"read_file"}
    if delegation:
        if delegation.pending:
            return {"task"}
        if any(BY_NAME[name].domain not in delegation.reports for name in delegation.dispatched):
            return set()
    return {"plan_campaign"}


async def guarded_model_call(run, request, handler, permitted, *, actor="supervisor"):
    tools = [tool for tool in request.tools if getattr(tool, "name", None) in permitted]
    names = sorted(tool.name for tool in tools)
    estimate = count_tokens_approximately(
        [request.system_message, *request.messages] if request.system_message else request.messages,
        tools=tools,
    )
    limits = run.limits
    if run.model_calls >= limits.model_calls:
        raise HarnessStop("MODEL_CALL_LIMIT", "本次运行达到模型调用上限。")
    if run.input_tokens + run.input_reserved + estimate > limits.input_tokens:
        raise HarnessStop("INPUT_TOKEN_LIMIT", "本次运行达到模型输入 token 上限。")
    allocation = min(
        limits.per_call_output_tokens,
        limits.output_tokens - run.output_tokens - run.output_reserved,
    )
    if allocation <= 0:
        raise HarnessStop("OUTPUT_TOKEN_LIMIT", "本次运行达到模型输出 token 上限。")
    estimated = limits.estimate_cost(
        run.input_tokens + run.input_reserved + estimate,
        run.output_tokens + run.output_reserved + allocation,
    )
    if limits.max_cost_micros is not None and estimated > limits.max_cost_micros:
        raise HarnessStop("COST_LIMIT", "下一次模型调用的预计费用超出运行上限。")
    run.model_calls += 1
    call = run.model_calls
    if actor == "supervisor":
        run.visible_tools.update(names)
    run.note("model.started", call=call, actor=actor, tools=names)
    # 主 Agent 和并行研究角色共享账本。先预留在途调用的输入和输出，再等待模型返回，
    # 防止两个同时发出的调用分别读到同一笔剩余额度。
    run.input_reserved += estimate
    run.output_reserved += allocation
    try:
        response = await handler(
            request.override(
                tools=tools,
                model_settings={**(request.model_settings or {}), "max_tokens": allocation},
            )
        )
    finally:
        run.input_reserved -= estimate
        run.output_reserved -= allocation
    model_response = getattr(response, "model_response", response)
    replies = model_response.result if hasattr(model_response, "result") else [model_response]
    messages = [message for message in replies if isinstance(message, AIMessage)]
    usage = [message.usage_metadata for message in messages if message.usage_metadata]
    actual_input = sum(item["input_tokens"] for item in usage) if usage else estimate
    actual_output = (
        sum(item["output_tokens"] for item in usage)
        if usage
        else count_tokens_approximately(messages)
    )
    run.input_tokens += actual_input
    run.output_tokens += actual_output
    run.reported_usage_calls += bool(usage)
    totals = run.usage_by_actor.setdefault(
        actor, {"model_calls": 0, "input_tokens": 0, "output_tokens": 0}
    )
    totals["model_calls"] += 1
    totals["input_tokens"] += actual_input
    totals["output_tokens"] += actual_output
    run.note(
        "model.completed",
        call=call,
        actor=actor,
        input_tokens=actual_input,
        output_tokens=actual_output,
        reported=bool(usage),
        requested_tools=[call["name"] for message in messages for call in message.tool_calls],
    )
    if run.input_tokens > limits.input_tokens or run.output_tokens > limits.output_tokens:
        raise HarnessStop("TOKEN_LIMIT", "实际模型用量超过运行上限，结果已阻断。")
    charged = limits.estimate_cost(run.input_tokens, run.output_tokens)
    if limits.max_cost_micros is not None and charged > limits.max_cost_micros:
        raise HarnessStop("COST_LIMIT", "按实际 token 计算的预计费用已超出上限。")
    return response


class HarnessGuard(AgentMiddleware):
    async def awrap_model_call(self, request, handler):
        context = request.runtime.context
        run = context.harness
        permitted = {context.intent.tool_name}
        if run.variant != "baseline" and context.intent.tool_name == "plan_campaign":
            permitted = _campaign_tools(run, context.delegation if run.variant == "multi" else None)
        if run.variant == "multi" and context.intent.tool_name == "plan_campaign" and permitted:
            (tool_name,) = permitted
            extra = None
            if tool_name == "task":
                extra = PENDING_ROLES + ", ".join(context.delegation.pending)
            elif tool_name == "read_file":
                path = POLICY_REPORT if SKILL_PATH in run.loaded_files else SKILL_PATH
                extra = f'Use read_file with file_path="{path}".'
            if extra:
                prompt = request.system_message
                blocks = [*prompt.content_blocks] if prompt else []
                request = request.override(
                    system_message=SystemMessage(
                        content_blocks=[*blocks, {"type": "text", "text": extra}]
                    )
                )
            request = request.override(tool_choice=tool_name)
        return await guarded_model_call(run, request, handler, permitted)

    async def awrap_tool_call(self, request, handler):
        context = request.runtime.context
        run = context.harness
        run.consume_tool()
        call = request.tool_call
        name, args = call["name"], call["args"]
        allowed = {context.intent.tool_name}
        if run.variant != "baseline" and context.intent.tool_name == "plan_campaign":
            allowed = _campaign_tools(run, context.delegation if run.variant == "multi" else None)
        reason = None
        role = None
        if name == "task" and name in allowed:
            role_name = args.get("subagent_type")
            if isinstance(role_name, str):
                role = context.delegation.pending.get(role_name)
            if role is None:
                reason = "只能分派当前范围内尚未完成的研究角色。"
        elif name not in allowed:
            reason = "当前运行无权使用该工具，或尚未完成必要的前置步骤。"
        elif name == "read_file":
            path = args.get("file_path")
            limit = args.get("limit")
            if (
                not isinstance(path, str)
                or path not in {SKILL_PATH, *run.report_files}
                or args.get("offset", 0) not in (0, None)
            ):
                reason = "只能从文件开头读取当前任务的技能或报告。"
            elif limit is not None and (not isinstance(limit, int) or not 25 <= limit <= 400):
                reason = "请使用默认读取范围，或指定 25 到 400 行。"
        elif name == "write_todos":
            todos = args.get("todos")
            if (
                not isinstance(todos, list)
                or not 1 <= len(todos) <= 8
                or any(
                    not isinstance(item, dict) or not 1 <= len(str(item.get("content", ""))) <= 160
                    for item in todos
                )
            ):
                reason = "请提交 1 至 8 个简短步骤。"
        if reason:
            run.note("tool.denied", tool=name, reason=reason)
            return ToolMessage(content=reason, name=name, tool_call_id=call["id"], status="error")
        started = perf_counter()
        details = {}
        if role:
            with context.delegation.dispatch(role, call["id"]) as task:
                details = task.event_fields
                result = await handler(
                    request.override(
                        tool_call={
                            **call,
                            "args": {
                                "description": f"Research the frozen scope as {role.name}.",
                                "subagent_type": role.name,
                            },
                        }
                    )
                )
        else:
            result = await handler(request)
        succeeded = isinstance(result, Command) or getattr(result, "status", None) == "success"
        run.note(
            "tool.executed",
            tool=name,
            status="ok" if succeeded else "error",
            duration_ms=round((perf_counter() - started) * 1000, 3),
            **details,
        )
        if succeeded and name == "write_todos":
            run.todos = args["todos"]
            run.note("planning.updated", count=len(run.todos))
        if succeeded and name == "read_file":
            path = args["file_path"]
            if path == SKILL_PATH and "# Promotion Planning" not in str(
                getattr(result, "content", "")
            ):
                run.note("file.invalid", path=path)
                return result
            run.loaded_files.add(path)
            if path == SKILL_PATH:
                run.note(
                    "skill.loaded",
                    skill="promotion_planning",
                    version=SKILL_VERSION,
                    path=path,
                    sha256=content_hash(promotion_skill()),
                    method="read_file",
                )
            else:
                run.note("file.read", path=path, **run.report_files[path])
        return result


class HarnessDemoModel(BaseChatModel):
    offered: frozenset[str] = frozenset()

    @property
    def _llm_type(self):
        return "commercepilot-deep-demo"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"offered": frozenset(tool.name for tool in tools)})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        done = {
            message.name
            for message in messages
            if isinstance(message, ToolMessage) and message.status == "success"
        }
        if simple := self.offered & {
            "get_operating_metrics",
            "draft_direct_discount",
            "review_campaign",
        }:
            tool_name, args = sorted(simple)[0], {}
        elif "write_todos" not in done:
            tool_name = "write_todos"
            args = {
                "todos": [
                    {"content": "读取推广规划技能", "status": "in_progress"},
                    {"content": "核对历史活动和政策证据", "status": "pending"},
                    {"content": "提交候选方向并运行优化", "status": "pending"},
                ]
            }
        elif "read_file" not in done:
            tool_name, args = "read_file", {"file_path": SKILL_PATH}
        elif HISTORY_TOOL not in done:
            tool_name, args = HISTORY_TOOL, {}
        elif POLICY_TOOL not in done:
            tool_name, args = POLICY_TOOL, {}
        elif (
            len(
                [
                    m
                    for m in messages
                    if isinstance(m, ToolMessage)
                    and m.name == "read_file"
                    and m.status == "success"
                ]
            )
            < 2
        ):
            tool_name, args = "read_file", {"file_path": POLICY_REPORT}
        elif "task" in self.offered:
            names = [
                str(block["text"]).removeprefix(PENDING_ROLES).split(", ")
                for msg in messages
                if isinstance(msg, SystemMessage)
                for block in msg.content_blocks
                if block.get("text", "").startswith(PENDING_ROLES)
            ]
            pending = names[-1] if names else BY_NAME
            calls = [
                {
                    "name": "task",
                    "args": {"description": "核查冻结范围。", "subagent_type": name},
                    "id": uuid4().hex,
                }
                for name in pending
            ]
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="", tool_calls=calls))]
            )
        else:
            tool_name, args = (
                "plan_campaign",
                {"directions": ["hold_regular_price", "limited_clearance"]},
            )
        choice = AIMessage(
            content="", tool_calls=[{"name": tool_name, "args": args, "id": uuid4().hex}]
        )
        return ChatResult(generations=[ChatGeneration(message=choice)])


def deep_runner(model, tools, context_schema, subagents=()):
    key = f"openai:{model.model_name}" if hasattr(model, "model_name") else "harnessdemomodel"
    register_harness_profile(
        key,
        HarnessProfile(
            excluded_tools=frozenset(
                {"execute", "write_file", "edit_file", "delete", "ls", "glob", "grep"}
            ),
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
            excluded_middleware=frozenset({"SummarizationMiddleware"}),
        ),
    )
    return create_deep_agent(
        model,
        tools=tools,
        system_prompt=DEEP_PROMPT + ("\n" + MULTI_PROMPT if subagents else ""),
        middleware=[TodoListMiddleware(), HarnessGuard()],
        subagents=list(subagents),
        skills=["/skills/"],
        backend=StateBackend(),
        context_schema=context_schema,
        checkpointer=False,
    )


def skill_files() -> dict:
    return {SKILL_PATH: create_file_data(promotion_skill())}

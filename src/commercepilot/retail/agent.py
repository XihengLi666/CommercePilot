import asyncio
import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from unicodedata import normalize
from urllib.parse import urlsplit
from uuid import uuid4

from deepagents.backends.utils import create_file_data
from langchain.agents import create_agent
from langchain.tools import ToolRuntime, tool
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from commercepilot.retail.database import record_run
from commercepilot.retail.decision_models import CampaignRequest
from commercepilot.retail.delegation import Delegation
from commercepilot.retail.fixtures import AS_OF, VERSION, content_hash
from commercepilot.retail.harness import (
    AGENT_VARIANTS,
    HISTORY_REPORT,
    HISTORY_TOOL,
    POLICY_REPORT,
    POLICY_TOOL,
    REPORT_LIMIT,
    AgentVariant,
    HarnessDemoModel,
    HarnessGuard,
    HarnessLimits,
    HarnessRun,
    HarnessStop,
    deep_runner,
    pinned_baseline_prompt,
    skill_files,
)
from commercepilot.retail.mcp_client import RetailMcp, ToolFailure, open_mcp
from commercepilot.retail.metrics import AnalysisScope
from commercepilot.retail.model_usage import ModelUsage
from commercepilot.retail.promotions import PromotionRequest
from commercepilot.retail.reconciliation import reconcile_research
from commercepilot.retail.research_contracts import eligible_roles
from commercepilot.retail.specialist import specialists

PROMPT = (
    "你是模拟自营数码电商的内部运营助手。经营、库存、政策和竞品问题调用 "
    "get_operating_metrics；单品直降调用 draft_direct_discount；大促规划和对比调用 plan_campaign；"
    "模拟复盘调用 review_campaign。只调用一个符合意图的工具。"
    "应用已经解析当前查询的类目、预算和活动范围，工具接收到的是校验过的参数。"
    "不要输出私有信息、编造数值或执行真实交易。"
)
CATEGORIES = {"笔记本": "laptop", "显示器": "monitor", "手机": "phone", "键盘": "keyboard"}
COMPLEX = re.compile(r"大促|双十一|双11|全品类|跨品类|组合毛利|整体毛利|三.{0,2}策略|情景")
SALES = re.compile(r"销量|销售|毛利|库存|积压|流量|转化|政策|竞品|经营|口径|规则|原理")
PROMOTION = re.compile(r"促销|活动方案|直降|补贴|打折")
EXCLUSION = re.compile(r"排除|除了|不要|不含|不包含|不包括|不考虑|不参与|不选|跳过|剔除")
SKU_CODE = re.compile(r"(?<![A-Z0-9])(?:LAP|MON|PHO|KEY)-[A-Z0-9]{1,5}(?![A-Z0-9])")
LOOKBACK = re.compile(r"最近\s*(\d{1,3})\s*天")
AMOUNT = re.compile(
    r"(?:预算\s*(?:(?:上限|最多|至多|不超过)\s*)?|上限|不超过)\s*(?:为|是|:)?\s*"
    r"(\d+(?:\.\d{1,2})?)\s*(万)?\s*元"
)
CAMPAIGN_START = re.compile(
    r"(?:(?:活动)?(?:开始|起始)(?:日期|日)?\s*(?:为|是|:)?\s*)?"
    r"(\d{4}-\d{2}-\d{2})(?:\s*(?:开始|起))?"
)
CAMPAIGN_DAYS = re.compile(r"(?:活动(?:期限|时长)?|持续)\s*(?:最多|至多|不超过)?\s*(\d+)\s*天")
DISCOUNT = re.compile(r"(?:直降|折扣)\s*(\d+(?:\.\d{1,2})?)\s*%")
SKU_MARGIN = re.compile(
    r"(?:单品|SKU)\s*(?:最低)?毛利率?\s*(?:至少|不低于|≥|>=)?\s*(\d+(?:\.\d{1,2})?)\s*%"
)
PORTFOLIO_MARGIN = re.compile(
    r"(?:组合|整体)\s*毛利率?\s*(?:至少|不低于|≥|>=)?\s*(\d+(?:\.\d{1,2})?)\s*%"
)
UNPARSED_CONSTRAINT = re.compile(
    r"\d|[%元]|预算|折扣|毛利|限量|清仓率|缺货|每件|每单|每个|单件|"
    r"最多|至少|不超过|不低于|上限|下限|左右|以内|以上|以下|以外|"
    r"提前|延后|之前|之后|以前|以后|截止|截至|直到|直至|结束|开始|起始|日期|"
    r"周末|工作日|今天|明天|后天|[本上下]周|月底|月初|"
    r"[零〇一二两三四五六七八九十百千万]+\s*(?:天|周|月|件|折)|[<>≤≥]"
)
MODEL_QUESTION = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class Question(BaseModel):
    message: MODEL_QUESTION
    model: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None


@dataclass(frozen=True)
class Intent:
    scope: AnalysisScope
    promotion: PromotionRequest | None = None
    defaults: tuple[str, ...] = ()
    campaign: CampaignRequest | None = None
    review: bool = False
    evidence_query: str | None = None

    @property
    def tool_name(self) -> str:
        if self.campaign:
            return "review_campaign" if self.review else "plan_campaign"
        return "draft_direct_discount" if self.promotion else "get_operating_metrics"


def normalize_question(message: str) -> str:
    text = normalize("NFKC", message).upper().replace("显示屏", "显示器")
    return re.sub(r"(?<![\d,])\d{1,3}(?:,\d{3})+(?![\d,])",
                  lambda match: match[0].replace(",", ""), text)


def check_question(message: str) -> Intent:
    message = normalize_question(message)
    selected = [category for label, category in CATEGORIES.items() if label in message]
    if COMPLEX.search(message) or "复盘" in message:
        return _campaign_intent(message, selected)
    if len(selected) > 1 or EXCLUSION.search(message):
        raise ValueError("请指定一个类目，或使用直降表单设置需排除的 SKU。")
    skus = set(SKU_CODE.findall(message))
    if len(skus) > 1:
        raise ValueError("经营问答一次支持一个具体 SKU。")
    scope = AnalysisScope(
        category=selected[0] if selected else None,
        sku=next(iter(skus), None),
        days=int(match[1]) if (match := LOOKBACK.search(message)) else 30,
    )
    if PROMOTION.search(message) and not re.search(r"促销政策|促销资格", message):
        return _promotion_intent(message, scope)
    if not (selected or skus or SALES.search(message)):
        raise ValueError("请问具体经营问题，例如「最近 30 天键盘销量、库存和政策怎么样？」。")
    return Intent(
        scope, evidence_query=message if re.search(r"政策|口径|规则|原理", message) else None
    )


def _campaign_intent(message: str, categories: list[str]) -> Intent:
    budget, margin = AMOUNT.search(message), PORTFOLIO_MARGIN.search(message)
    if not (budget and margin):
        raise ValueError("请提供大促预算和组合毛利率底线，例如：预算 50 万元，整体毛利至少 15%。")
    start = CAMPAIGN_START.search(message)
    duration = CAMPAIGN_DAYS.search(message)
    lookback = LOOKBACK.search(message)
    remaining = re.sub(r"双11|三种策略|低基高", "", message)
    for pattern in (AMOUNT, PORTFOLIO_MARGIN, CAMPAIGN_START, CAMPAIGN_DAYS, LOOKBACK):
        remaining = pattern.sub("", remaining, count=1)
    if EXCLUSION.search(remaining) or UNPARSED_CONSTRAINT.search(remaining):
        raise ValueError("大促包含待澄清的条件；可用 campaign CLI 明确传入活动和排除参数。")
    defaults = []
    if start is None:
        defaults.append("开始日默认是 Golden Demo 的 2026-11-05")
    if duration is None:
        defaults.append("活动期限默认 7 天")
    request = CampaignRequest(
        as_of=AS_OF,
        campaign_start=date.fromisoformat(start[1]) if start else date(2026, 11, 5),
        campaign_days=int(duration[1]) if duration else 7,
        lookback_days=int(lookback[1]) if lookback else 30,
        categories=categories or tuple(CATEGORIES.values()),
        budget_cents=int(Decimal(budget[1]) * (1_000_000 if budget[2] else 100)),
        min_portfolio_margin_bps=int(Decimal(margin[1]) * 100),
    )
    return Intent(
        AnalysisScope(), defaults=tuple(defaults), campaign=request, review="复盘" in message
    )


def _promotion_intent(message: str, scope: AnalysisScope) -> Intent:
    budget = AMOUNT.search(message)
    if not budget:
        raise ValueError("请给出一个明确的直降补贴预算，例如「键盘积压直降，预算 2 万元」。")
    start = CAMPAIGN_START.search(message)
    duration = CAMPAIGN_DAYS.search(message)
    discount = DISCOUNT.search(message)
    margin = SKU_MARGIN.search(message)

    # Leave any second or unrecognized constraint visible before applying defaults.
    remaining = SKU_CODE.sub("", message)
    for pattern in (LOOKBACK, AMOUNT, CAMPAIGN_START, CAMPAIGN_DAYS, DISCOUNT, SKU_MARGIN):
        remaining = pattern.sub("", remaining, count=1)
    if UNPARSED_CONSTRAINT.search(remaining):
        raise ValueError("存在未能解析或重复的促销条件。请明确活动日期、天数、折扣和单品毛利下限。")

    defaults = tuple(
        text
        for value, text in (
            (start, "开始日默认是快照次日"),
            (duration, "活动期限默认 7 天"),
            (discount, "折扣默认 10%"),
        )
        if value is None
    )
    return Intent(
        scope,
        PromotionRequest(
            scope=scope,
            budget_cents=int(Decimal(budget[1]) * (1_000_000 if budget[2] else 100)),
            campaign_start=date.fromisoformat(start[1]) if start else AS_OF + timedelta(days=1),
            campaign_days=int(duration[1]) if duration else 7,
            discount_bps=int(Decimal(discount[1]) * 100) if discount else 1000,
            min_sku_margin_bps=int(Decimal(margin[1]) * 100) if margin else None,
        ),
        defaults,
    )


@dataclass(frozen=True)
class OperationsContext:
    client: RetailMcp
    intent: Intent
    harness: HarnessRun
    spans: list[dict] = field(default_factory=list)
    cached_research: dict | None = None
    delegation: Delegation | None = None

    async def call(self, name: str, arguments: dict) -> dict:
        self.harness.consume_mcp()
        return await self.client.call(name, arguments, self.spans)


@tool("get_operating_metrics", response_format="content_and_artifact", return_direct=True)
async def _metrics(runtime: ToolRuntime[OperationsContext]) -> tuple[str, dict | None]:
    """查询成交销量、销售、库存、政策或竞品指标。"""
    context = runtime.context
    if context.intent.tool_name != "get_operating_metrics":
        return "当前问题需要其他工具。", None
    result = await context.call(
        "get_operating_metrics", {"scope": context.intent.scope.model_dump()}
    )
    if query := context.intent.evidence_query:
        evidence = await context.call("retrieve_knowledge", {"query": query})
        result["evidence"] = evidence["evidence"]
    return "已读取经营快照。", result


@tool("draft_direct_discount", response_format="content_and_artifact", return_direct=True)
async def _promotion(runtime: ToolRuntime[OperationsContext]) -> tuple[str, dict | None]:
    """用校验过的预算、档位和活动日期生成单品直降草稿。"""
    context = runtime.context
    request = context.intent.promotion
    if request is None:
        return "当前查询缺少试算条件。", None
    result = await context.call(
        "draft_direct_discount", {"request": request.model_dump(mode="json")}
    )
    return "已试算单品直降。", result


async def _campaign_history(context: OperationsContext) -> dict:
    if context.cached_research is not None:
        return context.cached_research["historical_promotions"]
    return await context.call(
        "get_promotion_history",
        {"categories": list(context.intent.campaign.categories), "limit": 8},
    )


async def _campaign_policy(context: OperationsContext) -> list[dict]:
    if context.cached_research is not None:
        return context.cached_research["policy_evidence"]
    result = await context.call(
        "retrieve_knowledge",
        {
            "query": "营销政策 最低SKU毛利率 活动期限 促销补贴预算 组合毛利率",
            "doc_type": "marketing",
        },
    )
    return result["evidence"]


def _report_file(
    runtime, path: str, data: dict, evidence_ids: list[str], tool_name: str
) -> Command:
    content = json.dumps(data, ensure_ascii=False, indent=2)
    size = len(content.encode())
    if size > REPORT_LIMIT:
        raise HarnessStop("FILE_LIMIT", "研究报告超过任务文件大小上限。")
    run = runtime.context.harness
    metadata = {"bytes": size, "sha256": content_hash(content), "evidence_ids": evidence_ids}
    run.report_files[path] = metadata
    run.note("file.offloaded", path=path, **metadata)
    run.note(
        "research.reused" if runtime.context.cached_research else "research.completed",
        tool=tool_name,
        evidence_count=len(evidence_ids),
    )
    handoff = "证据 ID " + "、".join(evidence_ids) if evidence_ids else "未找到适用证据"
    return Command(
        update={
            "files": {path: create_file_data(content)},
            "messages": [
                ToolMessage(
                    content=f"{handoff}。完整资料见 {path}。",
                    name=tool_name,
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )


@tool(HISTORY_TOOL)
async def _research_history(runtime: ToolRuntime[OperationsContext]) -> Command:
    """查询同快照的历史促销，并返回任务内历史活动报告的引用。"""
    context = runtime.context
    history = await _campaign_history(context)
    ids = [entry["campaign_id"] for entry in history["items"]]
    result = _report_file(runtime, HISTORY_REPORT, history, ids, HISTORY_TOOL)
    context.harness.research["historical_promotions"] = history
    return result


@tool(POLICY_TOOL)
async def _research_policy(runtime: ToolRuntime[OperationsContext]) -> Command:
    """检索同快照适用的营销政策，并返回任务内政策证据文件的引用。"""
    context = runtime.context
    evidence = await _campaign_policy(context)
    data = {"snapshot_id": context.client.snapshot_id, "evidence": evidence}
    result = _report_file(
        runtime, POLICY_REPORT, data, [entry["id"] for entry in evidence], POLICY_TOOL
    )
    context.harness.research["policy_evidence"] = evidence
    return result


Direction = Literal[
    "hold_regular_price", "limited_clearance", "limited_markdown", "market_response"
]


@tool("plan_campaign", response_format="content_and_artifact", return_direct=True)
async def _campaign(
    runtime: ToolRuntime[OperationsContext],
    directions: Annotated[list[Direction], Field(min_length=1, max_length=4)] | None = None,
) -> tuple[str, dict | None]:
    """用候选方向说明研究判断，调用确定性引擎比较三种方案。方向不改变候选域。"""
    context = runtime.context
    request = context.intent.campaign
    if request is None or context.intent.review:
        return "缺少大促规划条件。", None
    research = (
        context.harness.research
        if context.harness.variant != "baseline"
        else {
            "historical_promotions": await _campaign_history(context),
            "policy_evidence": await _campaign_policy(context),
        }
    )
    # 优化参数来自应用已校验的活动请求。模型给出的方向保留为解释，三个 Agent 模式共用候选集。
    result = await context.call("optimize_campaign", {"request": request.model_dump(mode="json")})
    result["research"] = research
    if context.delegation:
        result["specialist_reports"] = context.delegation.reports
        reconcile_research(result, context.delegation.reports)
        context.harness.note(
            "research.reconciled",
            conflicts=len(result.get("conflicts", [])),
            reports={
                domain: {"report_id": report["report_id"], "status": report["status"]}
                for domain, report in context.delegation.reports.items()
            },
        )
    result["candidate_directions"] = list(
        dict.fromkeys(directions or ["hold_regular_price", "limited_clearance"])
    )
    result["planning_evidence_ids"] = [
        *[item["campaign_id"] for item in research["historical_promotions"]["items"]],
        *[entry["id"] for entry in research["policy_evidence"]],
    ]
    if context.delegation:
        market = context.delegation.reports.get("market", {})
        if market.get("status") != "ok" and "market_response" in result["candidate_directions"]:
            result["candidate_directions"].remove("market_response")
            if not result["candidate_directions"]:
                result["candidate_directions"].append("hold_regular_price")
    if "market_response" in result["candidate_directions"]:
        quotes = [
            row["quote"]["source_id"] for row in result.get("evidence", []) if row.get("quote")
        ]
        if quotes:
            result["planning_evidence_ids"].extend(quotes[:5])
        else:
            result["candidate_directions"].remove("market_response")
    if context.delegation:
        result["planning_evidence_ids"] = list(
            dict.fromkeys(
                [
                    *result["planning_evidence_ids"],
                    *(
                        evidence
                        for report in context.delegation.reports.values()
                        if report["status"] == "ok"
                        for evidence in report["evidence_ids"]
                    ),
                ]
            )
        )
    if "run_id" in result:
        result["decision_run_id"] = result["run_id"]
    if not research["policy_evidence"]:
        result.setdefault("warnings", []).append("当前检索没有政策解释证据，请检查知识索引。")
    message = "已比较增长、均衡和利润策略。"
    if result["status"] == "needs_review":
        message = "当前政策需要人工核对，暂未生成草稿。"
    elif result["status"] != "feasible":
        message = "本次搜索没有可提交的合规草稿，详见求解状态。"
    return message, result


@tool("review_campaign", response_format="content_and_artifact", return_direct=True)
async def _review(runtime: ToolRuntime[OperationsContext]) -> tuple[str, dict | None]:
    """Replay a frozen validated campaign and compare synthetic execution against its plan."""
    context = runtime.context
    request = context.intent.campaign
    if request is None or not context.intent.review:
        return "缺少活动复盘条件。", None
    result = await context.call("replay_campaign", {"request": request.model_dump(mode="json")})
    evidence = await context.call(
        "retrieve_knowledge",
        {
            "query": "复盘口径 计划与执行 隔离环境 模拟执行",
            "doc_type": "business",
        },
    )
    result["evidence"] = evidence["evidence"]
    message = "已对比计划与隔离模拟执行。" if result["status"] == "ok" else "当前没有可复盘的方案。"
    return message, result


class DemoModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "retail-demo"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(
        self,
        messages: Sequence[BaseMessage],
        stop=None,
        run_manager=None,
        **kwargs,
    ) -> ChatResult:
        message = next(item for item in reversed(messages) if isinstance(item, HumanMessage))
        intent = check_question(str(message.content))
        reply = AIMessage(
            content="",
            tool_calls=[{"name": intent.tool_name, "args": {}, "id": uuid4().hex}],
        )
        return ChatResult(generations=[ChatGeneration(message=reply)])


class OperationsAgent:
    def __init__(
        self,
        dsn: str,
        *,
        variant: AgentVariant | None = None,
        limits: HarnessLimits | None = None,
        usage: ModelUsage | None = None,
        model: str | None = None,
    ):
        self.dsn = dsn
        self.variant = variant or os.getenv("COMMERCEPILOT_AGENT_VARIANT") or "baseline"
        if self.variant not in AGENT_VARIANTS:
            raise ValueError(f"Agent 模式应为 {', '.join(AGENT_VARIANTS)}。")
        self.limits = limits or HarnessLimits.from_env(multi=self.variant == "multi")
        if model is None:
            model = os.getenv("COMMERCEPILOT_MODEL")
        self.model = model or "local-demo"
        self.usage = usage if usage is not None else ModelUsage()
        self.mode: Literal["demo", "model"] = "model" if model else "demo"
        if model:
            key = os.getenv("COMMERCEPILOT_MODEL_API_KEY")
            if not key:
                raise ValueError("请配置 COMMERCEPILOT_MODEL_API_KEY。")
            base_url = os.getenv("COMMERCEPILOT_MODEL_BASE_URL")
            # DeepSeek's thinking mode rejects the named tool choices used by the harness.
            deepseek_options = (
                {"extra_body": {"thinking": {"type": "disabled"}}}
                if urlsplit(base_url or "").hostname == "api.deepseek.com"
                else {}
            )
            chat = ChatOpenAI(
                model=model,
                api_key=key,
                base_url=base_url,
                max_retries=0,
                timeout=12,
                use_responses_api=False,
                callbacks=[self.usage],
                **deepseek_options,
            )
        else:
            chat = HarnessDemoModel() if self.variant != "baseline" else DemoModel()
        self.chat = chat
        tools = [_metrics, _promotion, _campaign, _review]
        if self.variant != "baseline":
            self.runner = deep_runner(
                chat,
                [*tools, _research_history, _research_policy],
                OperationsContext,
                specialists(chat, self.mode == "demo") if self.variant == "multi" else (),
            )
        else:
            self.runner = create_agent(
                model=chat,
                tools=tools,
                context_schema=OperationsContext,
                middleware=[pinned_baseline_prompt(PROMPT), HarnessGuard()],
                checkpointer=False,
            )

    def ask(self, message: str) -> dict:
        return asyncio.run(self.aask(message))

    async def aclose(self) -> None:
        if isinstance(self.chat, ChatOpenAI):
            await self.chat.root_async_client.close()

    async def aask(self, message: str, client: RetailMcp | None = None) -> dict:
        try:
            intent = check_question(message)
        except ValidationError:
            return {
                "status": "needs_input",
                "mode": self.mode,
                "message": "请检查时间窗口、预算、活动天数及折扣档位。可用右侧促销表单。",
            }
        except ValueError as exc:
            return {"status": "needs_input", "mode": self.mode, "message": str(exc)}

        try:
            if client is None:
                async with open_mcp(self.dsn) as connection:
                    return await self.run_prepared(message, intent, connection)
            return await self.run_prepared(message, intent, client)
        except ToolFailure as exc:
            return {
                "status": "timeout" if exc.code == "TIMEOUT" else "error",
                "mode": self.mode,
                "error_type": exc.code,
                "message": str(exc),
            }

    async def run_prepared(
        self,
        message: str,
        intent: Intent,
        client: RetailMcp,
        *,
        history: Sequence[BaseMessage] = (),
        cached_research: dict | None = None,
        cached_specialists: dict | None = None,
    ) -> dict:
        started = datetime.now(UTC)
        run = HarnessRun(self.variant, self.limits)
        spans = []
        delegation = None
        if (
            self.variant == "multi"
            and intent.tool_name == "plan_campaign"
            and intent.campaign
            and eligible_roles(intent.campaign)
        ):
            delegation = Delegation(
                self.dsn,
                client.snapshot_id,
                client.owner,
                intent.campaign,
                run,
                spans,
                dict(cached_specialists or {}),
            )
        context = OperationsContext(client, intent, run, spans, cached_research, delegation)
        inputs = {"messages": [*history, HumanMessage(content=message)]}
        if self.variant != "baseline" and intent.tool_name == "plan_campaign":
            inputs["files"] = skill_files()
        try:
            async with asyncio.timeout(self.limits.wall_seconds):
                reply = await self.runner.ainvoke(
                    inputs,
                    config={"recursion_limit": self.limits.model_calls * 10 + 8},
                    context=context,
                )
        except ToolFailure:
            await asyncio.to_thread(self._trace, started, context, client.snapshot_id)
            raise
        except (HarnessStop, TimeoutError, GraphRecursionError) as exc:
            if isinstance(exc, HarnessStop):
                code, message = exc.code, str(exc)
            elif isinstance(exc, TimeoutError):
                code, message = "HARNESS_TIMEOUT", "本次运行超出时限。"
            else:
                code, message = "GRAPH_LIMIT", "本次运行达到图执行步数上限。"
            run.note("run.blocked", code=code)
            trace = await asyncio.to_thread(self._trace, started, context, client.snapshot_id)
            return {
                "status": "timeout" if isinstance(exc, TimeoutError) else "error",
                "mode": self.mode,
                "agent_variant": self.variant,
                "error_type": code,
                "message": message,
                "harness": run.report(),
                "trace_id": trace["run_id"],
            }
        # 业务响应以目标工具实际返回的结构化数据为准，模型的其他消息只用于编排和追踪。
        tool_result = next(
            (
                item
                for item in reversed(reply["messages"])
                if isinstance(item, ToolMessage) and item.name == intent.tool_name and item.artifact
            ),
            None,
        )
        trace = await asyncio.to_thread(self._trace, started, context, client.snapshot_id)
        if not tool_result:
            return {
                "status": "needs_input",
                "mode": self.mode,
                "agent_variant": self.variant,
                "harness": run.report(),
                "trace_id": trace["run_id"],
                "message": "本次未取得所需的工具结果，请明确查询对象或使用结构化表单。",
            }
        data = {**tool_result.artifact, **trace, "tool_spans": context.spans}
        usage = [
            item.usage_metadata
            for item in reply["messages"][len(history) + 1 :]
            if isinstance(item, AIMessage) and item.usage_metadata
        ]
        return {
            "status": data.get("status", "ok"),
            "mode": self.mode,
            "agent_variant": self.variant,
            "harness": run.report(),
            "tool": tool_result.name,
            "message": tool_result.content,
            "defaults": list(intent.defaults),
            "model_usage": {
                key: sum(call.get(key, 0) for call in usage)
                for key in ("input_tokens", "output_tokens", "total_tokens")
            }
            if usage
            else None,
            "data": data,
        }

    def _trace(self, started: datetime, context: OperationsContext, snapshot_id: str) -> dict:
        native_events = tuple(
            (
                f"harness.{event['event']}",
                {key: value for key, value in event.items() if key != "event"},
            )
            for event in context.harness.events
        )
        return record_run(
            self.dsn,
            "retail.agent",
            started,
            {"snapshot_id": snapshot_id, "fixture_version": VERSION},
            tuple(
                ("tool.completed" if span["status"] == "ok" else "tool.failed", span)
                for span in context.spans
            )
            + native_events
            + (
                (
                    "harness.completed",
                    {
                        "variant": self.variant,
                        "subagent_calls": context.harness.report()["subagent_calls"],
                    },
                ),
            ),
        )

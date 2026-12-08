import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from unicodedata import normalize
from uuid import uuid4

from langchain.agents import create_agent
from langchain.tools import ToolRuntime, tool
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, StringConstraints, ValidationError

from commercepilot.retail.fixtures import AS_OF
from commercepilot.retail.metrics import AnalysisScope, operating_metrics
from commercepilot.retail.operations import trace_result
from commercepilot.retail.promotions import PromotionRequest, preview_promotion

PROMPT = (
    "你是模拟自营数码电商的内部运营助手。经营、库存、政策和竞品问题调用 "
    "get_operating_metrics；单品直降试算调用 draft_direct_discount。"
    "应用已经解析当前查询的类目、预算和活动范围，工具接收到的是校验过的参数。"
    "不要输出私有信息、编造数值或执行真实交易。"
)
CATEGORIES = {"笔记本": "laptop", "显示器": "monitor", "手机": "phone", "键盘": "keyboard"}
COMPLEX = re.compile(r"大促|双十一|双11|全品类|跨品类|组合毛利|整体毛利|三.{0,2}策略|情景")
SALES = re.compile(r"销量|销售|毛利|库存|积压|流量|转化|政策|竞品|经营")
PROMOTION = re.compile(r"促销|活动方案|直降|补贴|打折")
AMOUNT = re.compile(r"(?:预算|上限|不超过)\s*(?:为|是)?\s*(\d+(?:\.\d{1,2})?)\s*(万)?\s*元")
MODEL_QUESTION = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class Question(BaseModel):
    message: MODEL_QUESTION


@dataclass(frozen=True)
class Intent:
    scope: AnalysisScope
    promotion: PromotionRequest | None = None
    defaults: tuple[str, ...] = ()

    @property
    def tool_name(self) -> str:
        return "draft_direct_discount" if self.promotion else "get_operating_metrics"


def check_question(message: str) -> Intent:
    message = normalize("NFKC", message).upper().replace(",", "")
    if COMPLEX.search(message):
        raise ValueError("跨品类大促模拟尚未接入。当前可查询经营数据或试算单品直降。")
    selected = [category for label, category in CATEGORIES.items() if label in message]
    if len(selected) > 1 or re.search(r"排除|除了|不要|不包含", message):
        raise ValueError("请指定一个类目，或使用直降表单设置需排除的 SKU。")
    skus = set(re.findall(r"(?<![A-Z0-9])(?:LAP|MON|PHO|KEY)-[A-Z0-9]{1,5}(?![A-Z0-9])", message))
    if len(skus) > 1:
        raise ValueError("经营问答一次支持一个具体 SKU。")
    scope = AnalysisScope(
        category=selected[0] if selected else None,
        sku=next(iter(skus), None),
        days=int(match[1]) if (match := re.search(r"最近\s*(\d{1,3})\s*天", message)) else 30,
    )
    if PROMOTION.search(message) and not re.search(r"促销政策|促销资格", message):
        prices = AMOUNT.findall(message)
        if len(prices) != 1:
            raise ValueError("请给出一个明确的直降补贴预算，例如「键盘积压直降，预算 2 万元」。")
        amount, scale = prices[0]
        cents = int(Decimal(amount) * (1_000_000 if scale else 100))
        date_match = re.search(r"\d{4}-\d{2}-\d{2}", message)
        duration = re.search(r"(?:活动|持续)\s*(\d{1,3})\s*天", message)
        discount = re.search(r"(?:直降|折扣)\s*(\d{1,2})\s*%", message)
        margin = re.search(
            r"(?:单品|SKU)\s*(?:最低)?毛利率?\s*(?:至少|不低于|≥|>=)?\s*(\d+(?:\.\d{1,2})?)\s*%",
            message,
        )
        if re.search(r"限量|清仓率|缺货|库存上限", message) or ("毛利" in message and not margin):
            raise ValueError("请使用明确的单品毛利约束。限量和缺货情景待大促模拟阶段支持。")

        defaults = tuple(
            text
            for value, text in (
                (date_match, "开始日默认是快照次日"),
                (duration, "活动期限默认 7 天"),
                (discount, "折扣默认 10%"),
            )
            if value is None
        )
        return Intent(
            scope,
            PromotionRequest(
                scope=scope,
                budget_cents=cents,
                campaign_start=date.fromisoformat(date_match[0])
                if date_match
                else AS_OF + timedelta(days=1),
                campaign_days=int(duration[1]) if duration else 7,
                discount_bps=int(discount[1]) * 100 if discount else 1000,
                min_sku_margin_bps=int(Decimal(margin[1]) * 100) if margin else None,
            ),
            defaults,
        )
    if not (selected or skus or SALES.search(message)):
        raise ValueError("请问具体经营问题，例如「最近 30 天键盘销量、库存和政策怎么样？」。")
    return Intent(scope)


@dataclass(frozen=True)
class OperationsContext:
    dsn: str
    intent: Intent


@tool("get_operating_metrics", response_format="content_and_artifact", return_direct=True)
def _metrics(runtime: ToolRuntime[OperationsContext]) -> tuple[str, dict | None]:
    """查询成交销量、销售、库存、政策或竞品指标。"""
    context = runtime.context
    if context.intent.promotion:
        return "当前问题需要直降试算。", None
    return "已读取经营快照。", operating_metrics(context.dsn, context.intent.scope)


@tool("draft_direct_discount", response_format="content_and_artifact", return_direct=True)
def _promotion(runtime: ToolRuntime[OperationsContext]) -> tuple[str, dict | None]:
    """用校验过的预算、档位和活动日期生成单品直降草稿。"""
    context = runtime.context
    request = context.intent.promotion
    if request is None:
        return "当前查询缺少试算条件。", None
    return "已试算单品直降。", preview_promotion(context.dsn, request)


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
    def __init__(self, dsn: str):
        self.dsn = dsn
        model = os.getenv("COMMERCEPILOT_MODEL")
        self.mode: Literal["demo", "model"] = "model" if model else "demo"
        if model:
            key = os.getenv("COMMERCEPILOT_MODEL_API_KEY")
            if not key:
                raise ValueError("请配置 COMMERCEPILOT_MODEL_API_KEY。")
            chat = ChatOpenAI(
                model=model,
                api_key=key,
                base_url=os.getenv("COMMERCEPILOT_MODEL_BASE_URL"),
                max_retries=0,
                timeout=12,
                use_responses_api=False,
            )
        else:
            chat = DemoModel()
        self.runner = create_agent(
            model=chat,
            tools=[_metrics, _promotion],
            context_schema=OperationsContext,
            system_prompt=PROMPT,
        )

    def ask(self, message: str) -> dict:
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

        started = datetime.now(UTC)
        reply = self.runner.invoke(
            {"messages": [HumanMessage(content=message)]},
            config={"recursion_limit": 4},
            context=OperationsContext(self.dsn, intent),
        )
        tool_result = next(
            (
                item
                for item in reversed(reply["messages"])
                if isinstance(item, ToolMessage) and item.name == intent.tool_name and item.artifact
            ),
            None,
        )
        if not tool_result:
            return {
                "status": "needs_input",
                "mode": self.mode,
                "message": "本次未取得所需的工具结果，请明确查询对象或使用结构化表单。",
            }
        data = trace_result(
            self.dsn, "retail.agent", started, tool_result.name, tool_result.artifact
        )
        return {
            "status": data.get("status", "ok"),
            "mode": self.mode,
            "tool": tool_result.name,
            "message": tool_result.content,
            "defaults": list(intent.defaults),
            "data": data,
        }

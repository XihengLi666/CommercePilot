from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from langchain.agents import create_agent
from langchain.tools import ToolRuntime, tool
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from commercepilot.catalog import Product
from commercepilot.catalog_query import (
    CatalogMatch,
    CatalogQuery,
    Category,
    match_catalog,
    parse_query,
)
from commercepilot.config import Settings

Mode = Literal["demo", "model"]
PROMPT = """你是 CommercePilot 的 IT 设备目录助手。
如果问题包含一个或多个完整 SKU（如 AI-001），调用 get_products。
选购笔记本、工作站或外设时调用 search_products。可以补充明确的设备类别。
预算、显存、内存和 CUDA 约束由系统从当前请求读取。工具会直接返回结果。
只处理目录选型和规格问题。对闲聊或无关问题不调用工具。
不要编造库存、交期、询价结果或目录规格。"""
CLARIFY = "请告诉我设备类型、单台预算或具体 SKU，例如“3000 元以内的编程笔记本”。"


class AgentAnswer(BaseModel):
    answer: str
    mode: Mode
    tool: Literal["get_products", "search_products"] | None = None
    products: list[CatalogMatch] = Field(default_factory=list)
    missing_skus: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class CatalogContext:
    products: list[Product]
    prices: dict[str, int]
    query: CatalogQuery


def _tool_result(matches: list[CatalogMatch]) -> tuple[str, list[dict]]:
    return f"找到 {len(matches)} 个目录结果", [item.model_dump() for item in matches]


@tool(response_format="content_and_artifact", return_direct=True)
def get_products(runtime: ToolRuntime[CatalogContext]) -> tuple[str, list[dict]]:
    """根据用户明确提供的一个或多个 SKU 查询规格。仅当用户输入了完整 SKU 时使用。"""
    context = runtime.context
    matches = (
        match_catalog(context.products, context.prices, context.query) if context.query.skus else []
    )
    return _tool_result(matches)


@tool(response_format="content_and_artifact", return_direct=True)
def search_products(
    runtime: ToolRuntime[CatalogContext],
    category: Category | None = None,
) -> tuple[str, list[dict]]:
    """按用户的预算和配置筛选目录。类型可选，支持 laptop、workstation、accessory。"""
    context = runtime.context
    return _tool_result(match_catalog(context.products, context.prices, context.query, category))


class CatalogDemoModel(BaseChatModel):
    """离线演示模型，使用规则发出工具调用。"""

    @property
    def _llm_type(self) -> str:
        return "catalog-demo"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(
        self,
        messages: Sequence[BaseMessage],
        stop: list[str] | None = None,
        run_manager=None,
        **kwargs,
    ) -> ChatResult:
        question = next(
            message.content for message in reversed(messages) if isinstance(message, HumanMessage)
        )
        query = parse_query(str(question))
        calls = []
        if query.skus or query.can_search:
            calls.append(
                {
                    "name": "get_products" if query.skus else "search_products",
                    "args": {},
                    "id": uuid4().hex,
                }
            )
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content="" if calls else CLARIFY,
                        tool_calls=calls,
                    )
                )
            ]
        )


class ProcurementAgent:
    def __init__(self, settings: Settings):
        self.mode: Mode = "model" if settings.model else "demo"
        model: BaseChatModel
        if settings.model:
            if not settings.model_api_key:
                raise ValueError(
                    "COMMERCEPILOT_MODEL_API_KEY is required when model mode is enabled"
                )
            model = ChatOpenAI(
                model=settings.model,
                base_url=settings.model_base_url,
                api_key=settings.model_api_key,
                temperature=0,
                timeout=12,
                max_retries=0,
                use_responses_api=False,
            )
        else:
            model = CatalogDemoModel()
        self._agent = create_agent(
            model=model,
            tools=[get_products, search_products],
            system_prompt=PROMPT,
            context_schema=CatalogContext,
        )

    def ask(self, message: str, products: list[Product], prices: dict[str, int]) -> AgentAnswer:
        query = parse_query(message)
        if query.clarification:
            return AgentAnswer(mode=self.mode, answer=query.clarification)
        result = self._agent.invoke(
            {"messages": [HumanMessage(content=message)]},
            config={"recursion_limit": 4},
            context=CatalogContext(products, prices, query),
        )
        tool_message = next(
            (
                entry
                for entry in reversed(result["messages"])
                if isinstance(entry, ToolMessage) and entry.status == "success"
            ),
            None,
        )
        if tool_message is None:
            return AgentAnswer(mode=self.mode, answer=CLARIFY)
        matches = [CatalogMatch.model_validate(item) for item in tool_message.artifact]
        matched = {item.product.sku for item in matches}
        missing = [sku for sku in query.skus if sku not in matched]
        if matches and query.skus:
            lines = []
            for item in matches:
                product = item.product
                vram = f"{product.vram_gb} GB 独立显存" if product.vram_gb else "无独立显存"
                cuda = "支持 CUDA" if product.cuda else "不支持 CUDA"
                lines.append(f"{product.sku} 配备 {product.ram_gb} GB 内存，{vram}，{cuda}。")
            answer = "\n".join(lines)
        elif matches:
            answer = f"找到 {len(matches)} 个候选。可按目录参考价和配置对比。"
        elif query.skus:
            answer = "目录中没有符合当前条件的指定型号。"
        else:
            answer = "当前目录没有符合全部条件的商品。你可以修改预算或配置后再查询。"
        return AgentAnswer(
            answer=answer,
            mode=self.mode,
            products=matches,
            tool=tool_message.name,
            missing_skus=missing,
        )

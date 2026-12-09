import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from time import perf_counter
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError
from pydantic import AnyUrl

from commercepilot.retail.fixtures import AS_OF, SNAPSHOT_ID

POLICY_URI = "commercepilot://policy/retail-promotion"
PROMPT_NAME = "campaign_research"
FORWARDED = (
    "PGHOST",
    "PGPORT",
    "PGUSER",
    "PGPASSWORD",
    "PGSERVICE",
    "PGSERVICEFILE",
    "PGSSLMODE",
    "COMMERCEPILOT_EMBEDDING_MODEL",
    "COMMERCEPILOT_EMBEDDING_BASE_URL",
    "COMMERCEPILOT_EMBEDDING_API_KEY",
    "COMMERCEPILOT_EMBEDDING_MIN_SCORE",
)


class ToolFailure(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class RetailMcp:
    def __init__(
        self,
        session: ClientSession,
        allowed: frozenset[str],
        snapshot_id: str,
        owner: str | None = None,
    ):
        self.session = session
        self.allowed = allowed
        self.snapshot_id = snapshot_id
        self.owner = owner
        self.lock = asyncio.Lock()

    async def call(self, name: str, args: dict, spans: list[dict] | None = None) -> dict:
        started = perf_counter()
        query_id = str(uuid4())
        status = "ok"
        try:
            if name not in self.allowed:
                raise ToolFailure("FORBIDDEN", "此会话没有该工具权限。")
            async with self.lock:
                result = await self.session.call_tool(name, arguments=args)
            if result.isError:
                raise ToolFailure("INVALID_ARGUMENT", "MCP 工具无法接受这些参数。")
            envelope = result.structuredContent
            if not envelope or not ("data" in envelope or "error" in envelope):
                raise ToolFailure("UNAVAILABLE", "MCP 返回缺少结构化数据。")
            if error := envelope.get("error"):
                raise ToolFailure(error["code"], error["message"])
            data = envelope["data"]
            query_id = data.setdefault("query_id", query_id)
            return data
        except ToolFailure as exc:
            status = exc.code
            raise
        except McpError as exc:
            status = "TIMEOUT" if exc.error.code == -32001 else "UNAVAILABLE"
            raise ToolFailure(status, "MCP 调用没有完成。") from exc
        except (TimeoutError, OSError, RuntimeError) as exc:
            status = "TIMEOUT" if isinstance(exc, TimeoutError) else "UNAVAILABLE"
            raise ToolFailure(status, "MCP 服务连接中断。") from exc
        finally:
            if spans is not None:
                spans.append(
                    {
                        "tool": name,
                        "query_id": query_id,
                        "status": status,
                        "duration_ms": round((perf_counter() - started) * 1000, 3),
                    }
                )

    async def discover(self) -> dict:
        async with self.lock:
            resources = await self.session.list_resources()
            prompts = await self.session.list_prompts()
        return {
            "tools": sorted(self.allowed),
            "resources": [str(item.uri) for item in resources.resources],
            "prompts": [item.name for item in prompts.prompts],
        }

    async def policy_resource(self) -> dict:
        async with self.lock:
            resource = await self.session.read_resource(AnyUrl(POLICY_URI))
        return json.loads(resource.contents[0].text)

    async def research_prompt(self) -> str:
        async with self.lock:
            prompt = await self.session.get_prompt(PROMPT_NAME)
        return prompt.messages[0].content.text


@asynccontextmanager
async def open_mcp(
    dsn: str,
    *,
    role: str = "operations",
    owner: str | None = None,
    snapshot_id: str = SNAPSHOT_ID,
    as_of=AS_OF,
    command: StdioServerParameters | None = None,
) -> AsyncIterator[RetailMcp]:
    env = {name: os.environ[name] for name in FORWARDED if name in os.environ}
    env.update(COMMERCEPILOT_RETAIL_DSN=dsn, COMMERCEPILOT_MCP_ROLE=role)
    env.update(COMMERCEPILOT_MCP_SNAPSHOT_ID=snapshot_id, COMMERCEPILOT_MCP_AS_OF=as_of.isoformat())
    if owner:
        env["COMMERCEPILOT_MCP_OWNER"] = owner
    options = command or StdioServerParameters(
        command=sys.executable,
        args=["-m", "commercepilot.retail.mcp_server"],
        env=env,
    )
    caller_error = None
    try:
        async with stdio_client(options) as (read, write):
            async with ClientSession(
                read, write, read_timeout_seconds=timedelta(seconds=35)
            ) as session:
                await session.initialize()
                tools = await session.list_tools()
                try:
                    yield RetailMcp(
                        session, frozenset(tool.name for tool in tools.tools), snapshot_id, owner
                    )
                except Exception as exc:
                    caller_error = exc
    except (ExceptionGroup, McpError, OSError) as exc:
        raise ToolFailure("UNAVAILABLE", "无法建立或维持本地 MCP 会话。") from exc
    if caller_error is not None:
        raise caller_error


async def mcp_smoke(dsn: str) -> dict:
    async with open_mcp(dsn) as client:
        return {
            **await client.discover(),
            "policy": await client.policy_resource(),
            "prompt": await client.research_prompt(),
            "query_id": (
                await client.call("get_sales_metrics", {"scope": {"category": "keyboard"}})
            )["query_id"],
        }

import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from commercepilot.retail.harness import HarnessGuard, HarnessLimits, HarnessRun, HarnessStop


@pytest.mark.parametrize(
    "tool,args",
    [
        ("task", {"description": "delegate"}),
        ("execute", {"command": "echo sample"}),
        ("read_file", {"file_path": "/reports/other-run.json"}),
        ("read_file", {"file_path": "../outside.json"}),
        ("plan_campaign", {}),
    ],
)
def test_harness_rejects_unauthorized_or_premature_calls_before_dispatch(tool, args):
    run = HarnessRun("deep_single", HarnessLimits())
    run.todos.append({"content": "读取当前任务资料", "status": "in_progress"})
    context = SimpleNamespace(harness=run, intent=SimpleNamespace(tool_name="plan_campaign"))
    request = SimpleNamespace(
        runtime=SimpleNamespace(context=context),
        tool_call={"id": "denied", "name": tool, "args": args},
    )

    async def should_not_execute(_request):
        pytest.fail("Disallowed tool reached the runtime.")

    response = asyncio.run(HarnessGuard().awrap_tool_call(request, should_not_execute))
    assert response.status == "error"
    assert run.report()["subagent_calls"] == 0
    assert run.events[-1]["event"] == "tool.denied"


def test_mcp_budget_fails_before_consuming_extra_call():
    run = HarnessRun("deep_single", HarnessLimits(mcp_calls=1))
    run.consume_mcp()
    with pytest.raises(HarnessStop) as limited:
        run.consume_mcp()
    assert limited.value.code == "MCP_CALL_LIMIT"
    assert run.mcp_calls == 1


def test_configured_cost_limit_blocks_model_before_dispatch():
    limits = HarnessLimits(max_cost_micros=0, price_micros_per_million_tokens=(1000, 2000))
    run = HarnessRun("baseline", limits)
    context = SimpleNamespace(
        harness=run, intent=SimpleNamespace(tool_name="get_operating_metrics")
    )
    request = SimpleNamespace(
        runtime=SimpleNamespace(context=context),
        tools=[],
        system_message=None,
        messages=[HumanMessage("查询销量")],
    )

    async def should_not_execute(_request):
        pytest.fail("Cost guard dispatched a model request.")

    with pytest.raises(HarnessStop) as limited:
        asyncio.run(HarnessGuard().awrap_model_call(request, should_not_execute))
    assert limited.value.code == "COST_LIMIT"
    assert run.model_calls == 0
    assert run.report()["cost"] == {"status": "estimated", "cny_micros": 0}

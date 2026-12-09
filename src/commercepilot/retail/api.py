import asyncio
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from langgraph.errors import GraphRecursionError
from openai import APIError

from commercepilot.eval_hub.review import (
    check_review_connection,
    review_overview,
    review_report,
    review_trace,
)
from commercepilot.retail import database, operations
from commercepilot.retail.agent import OperationsAgent, Question
from commercepilot.retail.mcp_client import open_mcp
from commercepilot.retail.metrics import AnalysisScope
from commercepilot.retail.promotions import PromotionRequest
from commercepilot.retail.workflow import RetailWorkflow
from commercepilot.retail.workflow_models import (
    Confirmation,
    PreferenceKey,
    PreferencesPatch,
    RunFeedback,
    ThreadMessage,
    WorkflowConflict,
)
from commercepilot.retail.workflow_storage import (
    authenticate,
    create_session,
    create_thread,
    delete_thread,
    get_artifact,
    get_run,
    list_feedback,
    list_runs,
    list_threads,
    preferences,
    save_feedback,
    save_workbench_run,
    thread_history,
)

WEB_ROOT = Path(__file__).with_name("web")


def _reply(action: Callable[[], dict]) -> dict:
    try:
        return action()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(401, str(exc), headers={"WWW-Authenticate": "Bearer"}) from exc
    except WorkflowConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(503, "经营数据库暂不可用，请稍后再试。") from exc
    except (APIError, GraphRecursionError) as exc:
        raise HTTPException(502, "模型没有完成本次任务，可先使用经营查询和直降表单。") from exc


def create_app(dsn: str | None = None) -> FastAPI:
    dsn = dsn or database.app_dsn()
    agent = OperationsAgent(dsn)
    agents = {agent.model: agent}
    if agent.mode == "model":
        agents["local-demo"] = OperationsAgent(dsn, model="")
        for name in os.getenv("COMMERCEPILOT_MODEL_OPTIONS", "").split(","):
            name = name.strip()
            if name and name not in agents:
                agents[name] = OperationsAgent(dsn, model=name)
    workflow = RetailWorkflow(dsn, agent, agents)
    scheme = HTTPBearer(auto_error=False)
    page = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    # Cache each asset by content so a refreshed page never loads an older script.
    for asset in ("operations.css", "operations.js", "quality.js"):
        version = sha256((WEB_ROOT / asset).read_bytes()).hexdigest()[:12]
        path = f"/assets/{asset}"
        page = page.replace(path, f"{path}?v={version}")

    def session_owner(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(scheme)]):
        return _reply(lambda: authenticate(dsn, credentials.credentials if credentials else ""))

    Owner = Annotated[UUID, Depends(session_owner)]

    def review_database() -> str:
        review_dsn = os.getenv("COMMERCEPILOT_EVAL_REVIEW_DSN")
        if not review_dsn:
            raise HTTPException(503, "尚未连接评测库。请按 README 配置评测只读连接。")
        return _reply(lambda: check_review_connection(review_dsn))

    ReviewDatabase = Annotated[str, Depends(review_database)]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            async with open_mcp(dsn) as client:
                app.state.mcp = client
                yield
        finally:
            for option in agents.values():
                await option.aclose()

    app = FastAPI(
        title="CommercePilot · 电商大促智能决策平台",
        description="V4.1 · 模拟经营问答、大促规划和活动复盘",
        lifespan=lifespan,
    )
    app.mount("/assets", StaticFiles(directory=WEB_ROOT), name="assets")

    @app.get("/", include_in_schema=False)
    def home():
        return HTMLResponse(page, headers={"Cache-Control": "no-store"})

    @app.get("/health")
    def health():
        return _reply(lambda: database.health(dsn))

    @app.get("/snapshots/current")
    def current_snapshot():
        return _reply(lambda: database.snapshot(dsn))

    @app.get("/operations/metrics")
    def get_metrics(scope: Annotated[AnalysisScope, Query()]):
        return _reply(lambda: operations.metrics(dsn, scope))

    @app.post("/operations/promotion")
    def draft_promotion(request: PromotionRequest):
        return _reply(lambda: operations.promotion(dsn, request))

    @app.get("/operations/status")
    def status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        usage = {name: option.usage.snapshot() for name, option in agents.items()}
        return {
            "mode": agent.mode,
            "agent_variant": agent.variant,
            "model": agent.model,
            "usage": usage[agent.model],
            "model_usage": usage,
        }

    @app.post("/operations/ask")
    async def ask(
        question: Question,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(scheme)],
    ):
        selected = agents.get(question.model) if question.model is not None else agent
        if selected is None:
            raise HTTPException(422, "所选模型未配置，请刷新工作台后重试。")
        owner = await asyncio.to_thread(session_owner, credentials) if credentials else None
        client = getattr(app.state, "mcp", None)
        failed = False
        try:
            reply = await selected.aask(question.message, client)
        except (APIError, GraphRecursionError) as exc:
            failed = True
            reply = {"status": "error", "error_type": type(exc).__name__,
                     "message": "模型没有完成本次任务。"}
        if owner is not None:
            run_id = await asyncio.to_thread(
                _reply, lambda: save_workbench_run(
                    dsn, owner, question.message, selected.model, selected.variant,
                    getattr(client, "snapshot_id", None), reply,
                ),
            )
            reply["run_id"] = run_id
        if failed:
            raise HTTPException(502, reply["message"])
        return reply

    @app.post("/sessions", status_code=201)
    def new_session():
        return _reply(lambda: create_session(dsn))

    @app.post("/threads", status_code=201)
    def new_thread(owner: Owner):
        return _reply(lambda: create_thread(dsn, owner))

    @app.get("/threads")
    def threads(
        owner: Owner, limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        def read():
            with database.workflow_connection(dsn) as conn:
                rows = list_threads(conn, owner, limit + 1, offset)
                return {"threads": rows[:limit], "has_more": len(rows) > limit}

        return _reply(read)

    @app.get("/threads/{thread_id}/turns")
    def turns(
        thread_id: UUID, owner: Owner, limit: Annotated[int, Query(ge=1, le=100)] = 30,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        def read():
            with database.workflow_connection(dsn) as conn, conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                return thread_history(conn, owner, thread_id, limit, offset)

        return _reply(read)

    @app.delete("/threads/{thread_id}")
    def remove_thread(thread_id: UUID, owner: Owner):
        return _reply(lambda: delete_thread(dsn, owner, thread_id))

    @app.get("/threads/{thread_id}")
    def thread(thread_id: UUID, owner: Owner):
        return _reply(lambda: workflow.state(owner, thread_id))

    @app.post("/threads/{thread_id}/messages")
    def submit(thread_id: UUID, message: ThreadMessage, owner: Owner):
        return _reply(lambda: workflow.submit(owner, thread_id, message))

    @app.get("/runs")
    def runs(
        owner: Owner, limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
        status: Annotated[str | None, Query(max_length=40)] = None,
        model: Annotated[str | None, Query(max_length=200)] = None,
        agent_variant: Annotated[str | None, Query(max_length=40)] = None,
    ):
        def read():
            with database.workflow_connection(dsn) as conn:
                return {"runs": list_runs(conn, owner, limit, offset, status=status,
                                          model=model, agent_variant=agent_variant)}
        return _reply(read)

    @app.get("/runs/{run_id}/feedback")
    def feedback_list(run_id: UUID, owner: Owner):
        def read():
            with database.workflow_connection(dsn) as conn:
                return {"feedback": list_feedback(conn, owner, run_id)}
        return _reply(read)

    @app.post("/runs/{run_id}/feedback", status_code=201)
    def feedback(run_id: UUID, payload: RunFeedback, owner: Owner):
        def write():
            with database.workflow_connection(dsn) as conn:
                return save_feedback(conn, owner, run_id, payload.rating, payload.note)

        return _reply(write)

    @app.get("/runs/{run_id}")
    def run(run_id: UUID, owner: Owner):
        def read():
            with database.workflow_connection(dsn) as conn:
                return get_run(conn, owner, run_id)["response"]

        return _reply(read)

    @app.get("/runs/{run_id}/reports")
    def reports(run_id: UUID, owner: Owner):
        def read():
            with database.workflow_connection(dsn) as conn:
                entry = get_run(conn, owner, run_id)
                return [
                    {
                        **ref,
                        "report": conn.execute(
                            "SELECT payload FROM app.workflow_reports "
                            "WHERE report_id = %s AND thread_id = %s",
                            (ref["report_id"], entry["thread_id"]),
                        ).fetchone()["payload"],
                    }
                    for ref in entry["response"]["report_refs"]
                ]

        return _reply(read)

    def result_data(run_id: UUID, owner: UUID):
        with database.workflow_connection(dsn) as conn:
            if (data := get_artifact(conn, owner, run_id)) is None:
                raise LookupError("当前运行没有可读取的产物。")
            return data

    @app.get("/runs/{run_id}/artifact")
    def artifact(run_id: UUID, owner: Owner):
        return _reply(lambda: result_data(run_id, owner))

    @app.get("/runs/{run_id}/scenarios")
    def scenarios(run_id: UUID, owner: Owner):
        def read():
            data = result_data(run_id, owner)
            if "strategies" in data:
                return {
                    "baseline": data["baseline"],
                    "strategies": {
                        profile: entry.get("scenarios", [])
                        for profile, entry in data["strategies"].items()
                    },
                }
            if "simulated_actual" in data:
                return {"planned": data["planned"], "simulated_actual": data["simulated_actual"]}
            raise LookupError("当前运行没有模拟情景。")

        return _reply(read)

    @app.post("/runs/{run_id}/confirm")
    def confirm(run_id: UUID, confirmation: Confirmation, owner: Owner):
        return _reply(lambda: workflow.confirm(owner, run_id, confirmation))

    @app.get("/memory/preferences")
    def read_preferences(owner: Owner):
        return _reply(lambda: preferences(dsn, owner))

    @app.patch("/memory/preferences")
    def update_preferences(patch: PreferencesPatch, owner: Owner):
        return _reply(lambda: preferences(dsn, owner, patch=patch))

    @app.delete("/memory/preferences")
    def delete_preference(key: PreferenceKey, owner: Owner):
        return _reply(lambda: preferences(dsn, owner, delete=key))

    @app.get("/quality/evaluations")
    def evaluations(review_dsn: ReviewDatabase, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return _reply(lambda: review_overview(review_dsn))

    @app.get("/quality/evaluations/{run_id}")
    def evaluation(run_id: UUID, review_dsn: ReviewDatabase, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return _reply(lambda: review_report(review_dsn, run_id))

    @app.get("/quality/evaluation-results/{result_id}/trace")
    def evaluation_trace(
        result_id: UUID, review_dsn: ReviewDatabase, response: Response,
        source: Literal["workflow", "agent"] = "workflow",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        response.headers["Cache-Control"] = "no-store"
        return _reply(lambda: review_trace(review_dsn, result_id, source, limit, offset))

    return app

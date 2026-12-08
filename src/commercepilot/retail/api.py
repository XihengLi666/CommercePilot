from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.errors import GraphRecursionError
from openai import APIError

from commercepilot.retail import database, operations
from commercepilot.retail.agent import OperationsAgent, Question
from commercepilot.retail.metrics import AnalysisScope
from commercepilot.retail.promotions import PromotionRequest

WEB_ROOT = Path(__file__).with_name("web")


def _reply(action: Callable[[], dict]) -> dict:
    try:
        return action()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(503, "经营数据库暂不可用，请稍后再试。") from exc
    except (APIError, GraphRecursionError) as exc:
        raise HTTPException(502, "模型没有完成本次任务，可先使用经营查询和直降表单。") from exc


def create_app(dsn: str | None = None) -> FastAPI:
    dsn = dsn or database.app_dsn()
    agent = OperationsAgent(dsn)
    app = FastAPI(
        title="CommercePilot · 电商大促智能决策平台",
        description="V4.1 · 模拟经营指标、运营问答与单品直降试算",
    )
    app.mount("/assets", StaticFiles(directory=WEB_ROOT), name="assets")

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB_ROOT / "index.html")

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
    def status():
        return {"mode": agent.mode}

    @app.post("/operations/ask")
    def ask(question: Question):
        return _reply(lambda: agent.ask(question.message))

    return app

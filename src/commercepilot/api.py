from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.errors import GraphRecursionError
from openai import APIError
from pydantic import BaseModel

from commercepilot.catalog import Product, load_fixtures
from commercepilot.config import Settings
from commercepilot.history import ConversationStore
from commercepilot.history_api import AgentQuestion, create_history_router
from commercepilot.postgres import PostgresCatalog
from commercepilot.procurement_agent import AgentAnswer, Mode, ProcurementAgent

WEB_DIR = Path(__file__).with_name("web")


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    storage: Literal["fixtures", "postgres"]
    products: int
    knowledge_documents: int


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    db = PostgresCatalog(settings.database_host) if settings.database_host else None
    history = (
        ConversationStore(db.connect) if db else ConversationStore.local(settings.history_path)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        fixtures = await run_in_threadpool(load_fixtures, settings.public_fixtures)
        app.state.procurement_agent = await run_in_threadpool(ProcurementAgent, settings)
        if db:
            await run_in_threadpool(db.seed, fixtures)
            await run_in_threadpool(db.counts)
        await run_in_threadpool(history.initialize)
        app.state.fixtures = fixtures
        app.state.by_sku = {product.sku: product for product in fixtures.products}
        yield

    app = FastAPI(
        title="CommercePilot",
        description="B2B 采购助手 · 单 Agent 目录查询",
        version=version("commercepilot"),
        lifespan=lifespan,
    )
    app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html", media_type="text/html")

    @app.get("/agent/status", tags=["采购助手"])
    def agent_status() -> dict[str, Mode]:
        return {"mode": app.state.procurement_agent.mode}

    def query_agent(message: str) -> AgentAnswer:
        fixtures = app.state.fixtures
        try:
            products = db.products() if db else fixtures.products
            return app.state.procurement_agent.ask(message, products, fixtures.reference_prices)
        except psycopg.Error as exc:
            raise HTTPException(503, "商品目录暂时不可用，请稍后再试。") from exc
        except (APIError, GraphRecursionError) as exc:
            raise HTTPException(502, "模型暂时无法完成查询，请稍后再试。") from exc

    @app.post("/agent/ask", tags=["采购助手"])
    def ask_agent(question: AgentQuestion) -> AgentAnswer:
        return query_agent(question.message)

    app.include_router(create_history_router(history, query_agent))

    @app.get("/health", tags=["启动检查"])
    def health() -> Health:
        if db:
            try:
                products, documents = db.counts()
            except (psycopg.Error, RuntimeError) as exc:
                raise HTTPException(503, "PostgreSQL is unavailable") from exc
        else:
            products, documents = (
                len(app.state.fixtures.products),
                len(app.state.fixtures.documents),
            )
        if not products or not documents:
            raise HTTPException(503, "Catalog fixtures are unavailable")
        return Health(
            storage="postgres" if db else "fixtures",
            products=products,
            knowledge_documents=documents,
        )

    @app.get("/catalog/products", tags=["合成目录"])
    def list_products(limit: Annotated[int, Query(ge=1, le=100)] = 30) -> list[Product]:
        return db.products(limit) if db else app.state.fixtures.products[:limit]

    @app.get("/catalog/products/{sku}", tags=["合成目录"])
    def get_product(sku: str) -> Product:
        product = db.product(sku) if db else app.state.by_sku.get(sku)
        if product is None:
            raise HTTPException(404, "SKU not found")
        return product

    return app

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Annotated, Literal

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from commercepilot.catalog import Product, load_fixtures
from commercepilot.config import Settings
from commercepilot.postgres import PostgresCatalog


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    storage: Literal["fixtures", "postgres"]
    products: int
    knowledge_documents: int


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    db = PostgresCatalog(settings.database_host) if settings.database_host else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        fixtures = await run_in_threadpool(load_fixtures, settings.public_fixtures)
        if db:
            await run_in_threadpool(db.seed, fixtures)
            await run_in_threadpool(db.counts)
        app.state.fixtures = fixtures
        app.state.by_sku = {product.sku: product for product in fixtures.products}
        yield

    app = FastAPI(
        title="CommercePilot",
        description="B2B 采购助手 · M0 启动与合成目录",
        version=version("commercepilot"),
        lifespan=lifespan,
    )

    @app.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/docs")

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

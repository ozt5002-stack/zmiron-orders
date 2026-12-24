"""The web server. `create_app` takes settings so tests can use their own database."""
import logging
import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.config import Settings, load_settings
from app.db import connect, init_db
from app.llm import app_llm
from app.seed import load_samples

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    llm = app_llm(settings)  # fails here, at start, when live mode has no key

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        init_db(settings.db_path)
        load_samples(settings.db_path)
        yield

    # The automatic API pages would be extra open doors, so they are off.
    app = FastAPI(title="Zmiron Orders", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.llm = llm

    @app.get("/health")
    def health():
        try:
            with connect(settings.db_path) as con:
                con.execute("SELECT 1 FROM messages LIMIT 1")
            database = "ok"
        except sqlite3.Error:
            log.exception("health check: database failed")
            database = "error"
        ok = database == "ok"
        return JSONResponse(
            {"status": "ok" if ok else "error", "database": database, "mode": settings.llm_mode},
            status_code=200 if ok else 503,
        )

    return app

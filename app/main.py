"""The web server. `create_app` takes settings so tests can use their own database."""
import logging
import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.api import add_api
from app.auth import add_login
from app.config import ROOT, Settings, load_settings
from app.db import connect, init_db
from app.export import Exporter
from app.llm import app_llm
from app.seed import hold_samples, load_messages, load_samples
from app.transcriber import Listener, app_transcriber
from app.worker import Worker, recover

FIELDS = {  # what the clerk reads when the server refuses what she typed
    "phone": "הטלפון לא תקין. לדוגמה: 050-1234567",
    "quantity": "הכמות צריכה להיות גדולה מ-0, ועד 100,000",
    "text": "ההודעה צריכה להכיל טקסט, עד 2,000 תווים",
}
log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    llm = app_llm(settings)  # fails here, at start, when live mode has no key

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(settings.db_path)
        load_samples(settings.db_path)
        if settings.llm_mode == "replay":
            load_messages(settings.db_path, settings.upload_path)  # at every start: what is there already is not added again
        recover(settings.db_path)
        if settings.llm_mode == "live":
            hold_samples(settings.db_path)  # demo mode was stopped in the middle, and here each one would cost money
        app.state.worker = Worker(settings.db_path, llm)
        app.state.worker.start()
        app.state.listener = Listener(settings.db_path, settings.upload_path, app_transcriber(settings), app.state.worker.wake)
        app.state.listener.start()
        app.state.exporter = Exporter(settings.db_path, settings.export_path)
        app.state.exporter.start()
        yield
        app.state.exporter.stop()
        app.state.listener.stop()
        app.state.worker.stop()

    # The automatic API pages would be extra open doors, so they are off.
    app = FastAPI(title="Zmiron Orders", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.llm = llm
    add_login(app, settings)
    add_api(app, settings)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @app.get("/")
    def page():
        return FileResponse(ROOT / "static" / "index.html")

    @app.exception_handler(HTTPException)
    async def refused(_, error: HTTPException):
        return JSONResponse({"error": error.detail}, status_code=error.status_code)

    @app.exception_handler(OverflowError)  # an id that is too big for the database
    @app.exception_handler(RequestValidationError)
    async def not_valid(_, error):  # the default answer would repeat what was sent, also a password
        fields = [e["loc"][-1] for e in error.errors()] if isinstance(error, RequestValidationError) else []
        return JSONResponse({"error": next((FIELDS[f] for f in fields if f in FIELDS), "משהו בפרטים לא תקין")}, status_code=422)

    @app.get("/health")
    def health():
        try:
            with connect(settings.db_path) as con:
                con.execute("SELECT 1 FROM messages LIMIT 1")
            database = "ok"
        except sqlite3.Error:
            log.exception("health check: database failed")
            database = "error"
        worker = "ok" if all(t.alive() for t in (app.state.worker, app.state.listener, app.state.exporter)) else "error"
        ok = database == worker == "ok"
        return JSONResponse(
            {"status": "ok" if ok else "error", "database": database, "worker": worker, "mode": settings.llm_mode},
            status_code=200 if ok else 503,
        )

    return app

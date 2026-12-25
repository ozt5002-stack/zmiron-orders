"""Clerk login (R-20): a name from the list and a shared password. Production gives each clerk an account."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.config import Settings
from app.db import connect
from app.llm import utc_text

COOKIE = "session"
SESSION_LIFE = timedelta(hours=10)
MAX_FAILURES = 5
LOCK = timedelta(minutes=15)
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
OPEN_PATHS = {"/", "/health", "/api/login"}  # and /static/; every other path needs a session
UPLOAD_PATHS = {"/api/recordings"}           # the only one that takes a file and not JSON

HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
}


class Locked(Exception):
    pass


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def is_locked(con, name: str, now: datetime) -> bool:
    """The 5th wrong password within 15 minutes locks the name for 15 minutes from that moment."""
    rows = con.execute("SELECT at FROM login_failures WHERE name = ? ORDER BY at DESC LIMIT ?", (name, MAX_FAILURES)).fetchall()
    if len(rows) < MAX_FAILURES:
        return False
    last, first = (datetime.fromisoformat(rows[i]["at"]) for i in (0, -1))
    return last - first <= LOCK and now < last + LOCK


def login(db_path: Path, name: str, password: str, right_password: str, now: datetime,
          old_token: str | None = None) -> str | None:
    """Returns a new session token, or None. Raises Locked. The session that it replaces ends."""
    with connect(db_path, write=True) as con:
        known = con.execute("SELECT 1 FROM clerks WHERE name = ?", (name,)).fetchone() is not None
        if known and is_locked(con, name, now):
            raise Locked
        same = hmac.compare_digest(password.encode("utf-8", "replace"), right_password.encode())
        if not (known and same):
            if known:
                con.execute("INSERT INTO login_failures (name, at) VALUES (?, ?)", (name, utc_text(now)))
            return None
        con.execute("DELETE FROM login_failures WHERE name = ?", (name,))
        con.execute("DELETE FROM sessions WHERE expires_at <= ? OR token_hash = ?", (utc_text(now), digest(old_token or "")))
        token = secrets.token_urlsafe(32)
        con.execute("INSERT INTO sessions (token_hash, clerk, expires_at) VALUES (?, ?, ?)",
                    (digest(token), name, utc_text(now + SESSION_LIFE)))
        return token


def clerk_of(db_path: Path, token: str | None, now: datetime) -> str | None:
    if not token:
        return None
    with connect(db_path) as con:
        row = con.execute("SELECT clerk FROM sessions WHERE token_hash = ? AND expires_at > ?",
                          (digest(token), utc_text(now))).fetchone()
    return row["clerk"] if row else None


def refuse(status: int, text: str) -> JSONResponse:
    return JSONResponse({"error": text}, status_code=status)


class LoginForm(BaseModel):
    name: str = Field(max_length=100)
    password: str = Field(max_length=200)


def add_login(app: FastAPI, settings: Settings) -> None:
    now = lambda: datetime.now(timezone.utc)

    def check(request: Request) -> JSONResponse | None:
        try:
            host = urlsplit(f"//{request.headers.get('host', '')}")
        except ValueError:
            return refuse(400, "כתובת לא מוכרת")
        if host.hostname not in LOCAL_HOSTS:  # another site that points its name at this computer
            return refuse(400, "כתובת לא מוכרת")
        path = request.url.path
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("origin") != f"{request.url.scheme}://{host.netloc}":
                return refuse(403, "הבקשה לא הגיעה מהמסך של המערכת")
            kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if path not in UPLOAD_PATHS and kind != "application/json":
                return refuse(415, "סוג תוכן לא נתמך")
        if path == "/health":  # it reports a broken database, so it must not need one
            return None
        request.state.clerk = clerk_of(settings.db_path, request.cookies.get(COOKIE), now())
        if request.state.clerk is None and path not in OPEN_PATHS and not path.startswith("/static/"):
            return refuse(401, "צריך להתחבר")
        return None

    @app.middleware("http")
    async def guard(request: Request, call_next):
        response = check(request) or await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.get("/api/login")
    def login_state(request: Request):
        with connect(settings.db_path) as con:
            names = [r["name"] for r in con.execute("SELECT name FROM clerks ORDER BY name")]
        return {"clerk": request.state.clerk, "names": names, "mode": settings.llm_mode}

    @app.post("/api/login")
    def do_login(form: LoginForm, request: Request, response: Response):
        try:
            token = login(settings.db_path, form.name, form.password, settings.password, now(), request.cookies.get(COOKIE))
        except Locked:
            return refuse(429, "יותר מדי ניסיונות. השם נעול ל-15 דקות")
        if token is None:
            return refuse(401, "השם או הסיסמה לא נכונים")
        response.set_cookie(COOKIE, token, max_age=int(SESSION_LIFE.total_seconds()), httponly=True, samesite="strict")
        return {"clerk": form.name}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        with connect(settings.db_path) as con:
            con.execute("DELETE FROM sessions WHERE token_hash = ?", (digest(request.cookies[COOKIE]),))
        response.delete_cookie(COOKIE, httponly=True, samesite="strict")
        return {"clerk": None}

import json
from datetime import datetime, timedelta, timezone

import pytest

from app import auth
from app.config import load_settings
from app.db import connect

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
RIGHT = "test-password"
ORIGIN = {"Origin": "http://127.0.0.1:8000"}


def fail(db, name, *minutes):
    for m in minutes:
        assert auth.login(db, name, "wrong", RIGHT, NOW + timedelta(minutes=m)) is None


def attempt(db, name, minute, password=RIGHT):
    try:
        return "in" if auth.login(db, name, password, RIGHT, NOW + timedelta(minutes=minute)) else "wrong"
    except auth.Locked:
        return "locked"


@pytest.fixture
def db(client, settings):
    return settings.db_path


def sign_in(client, name="דנה", password=RIGHT):
    return client.post("/api/login", json={"name": name, "password": password}, headers=ORIGIN)


def test_every_route_but_the_open_ones_needs_a_session(client):
    checked = 0
    for route in client.app.routes:
        for method in getattr(route, "methods", None) or ["GET"]:
            if route.path in auth.OPEN_PATHS or route.path.startswith("/static"):
                continue
            path = route.path.replace("{", "").replace("}", "")
            r = client.request(method, path, headers={**ORIGIN, "Content-Type": "application/json"})
            assert r.status_code == 401, (method, route.path)
            checked += 1
    assert checked >= 1
    assert client.get("/api/anything").status_code == client.get("/staticx").status_code == 401
    assert client.get("/health").status_code == 200


def test_the_open_paths_are_exactly_these():
    assert auth.OPEN_PATHS == {"/", "/health", "/api/login"}


def test_login_and_logout(client, db):
    assert client.get("/api/login").json() == {"clerk": None, "names": ["דנה", "מיכל", "רונית"], "mode": "off"}
    r = sign_in(client)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=36000" in cookie
    assert client.get("/api/login").json()["clerk"] == "דנה"
    token = client.cookies["session"]
    with connect(db) as con:
        assert token not in [r["token_hash"] for r in con.execute("SELECT token_hash FROM sessions")]
    assert client.post("/api/logout", json={}, headers=ORIGIN).status_code == 200
    client.cookies.set("session", token)
    assert client.get("/api/login").json()["clerk"] is None


@pytest.mark.parametrize("name, password", [("דנה", "x"), ("דנה", ""), ("נועה", RIGHT), ("", RIGHT), ("דנה", "סיסמה")])
def test_a_wrong_name_or_password_gets_the_same_answer(client, name, password):
    r = sign_in(client, name, password)
    assert r.status_code == 401 and r.json() == {"error": "השם או הסיסמה לא נכונים"} and "set-cookie" not in r.headers


def test_the_fifth_wrong_password_locks_that_name_only(client):
    assert [sign_in(client, password="x").status_code for _ in range(5)] == [401] * 5
    assert sign_in(client).status_code == 429
    assert sign_in(client, "מיכל").status_code == 200


def test_four_wrong_passwords_do_not_lock(db):
    fail(db, "דנה", 0, 1, 2, 3)
    assert attempt(db, "דנה", 4) == "in"


def test_a_lock_lasts_fifteen_minutes_from_the_fifth_mistake(db):
    fail(db, "דנה", 0, 1, 2, 3, 14)
    assert attempt(db, "דנה", 15.5) == attempt(db, "דנה", 28.9) == "locked"
    assert attempt(db, "דנה", 29) == "in"


def test_five_mistakes_in_more_than_fifteen_minutes_do_not_lock(db):
    fail(db, "דנה", 0, 1, 2, 3, 15.1)
    assert attempt(db, "דנה", 15.2) == "in"


def test_exactly_fifteen_minutes_locks(db):
    fail(db, "דנה", 0, 1, 2, 3, 15)
    assert attempt(db, "דנה", 16) == "locked"


def test_a_right_password_clears_the_mistakes(db):
    fail(db, "דנה", 0, 1, 2, 3)
    assert attempt(db, "דנה", 4) == "in"
    fail(db, "דנה", 5)
    assert attempt(db, "דנה", 6) == "in"


def test_unknown_names_are_not_stored(db):
    fail(db, "x" * 90, 0, 0, 0, 0, 0, 0)
    with connect(db) as con:
        assert con.execute("SELECT count(*) FROM login_failures").fetchone()[0] == 0


def test_a_session_ends_after_ten_hours(db):
    token = auth.login(db, "דנה", RIGHT, RIGHT, NOW)
    assert auth.clerk_of(db, token, NOW + timedelta(hours=9, minutes=59)) == "דנה"
    assert auth.clerk_of(db, token, NOW + timedelta(hours=10)) is None
    assert auth.clerk_of(db, "x", NOW) is auth.clerk_of(db, None, NOW) is None


@pytest.mark.parametrize("headers, status", [
    ({}, 403), ({"Origin": "http://evil.example"}, 403), ({"Origin": "null"}, 403), ({"Origin": "http://127.0.0.1:9999"}, 403),
    ({"Origin": "https://127.0.0.1:8000"}, 403), ({**ORIGIN, "Host": "evil.example"}, 400),
    ({"Origin": "http://evil.example", "Host": "evil.example"}, 400), (ORIGIN, 200)])
def test_changes_from_another_site_are_refused(client, headers, status):
    assert client.post("/api/login", json={"name": "דנה", "password": RIGHT}, headers=headers).status_code == status


def test_only_json_changes_are_accepted(client):
    r = client.post("/api/login", content='{"name": "דנה", "password": "test-password"}'.encode(), headers={**ORIGIN, "Content-Type": "text/plain"})
    assert r.status_code == 415


def test_security_headers_are_on_every_answer(client):
    for path in ("/health", "/api/x"):
        assert "default-src 'self'" in client.get(path).headers["content-security-policy"]


def test_an_error_never_repeats_what_was_sent(client):
    for body in ({"password": "my secret"}, {"name": "דנה", "password": "my secret" * 50}, {"name": "דנה", "password": "my secret \ud800"},
                 {"name": "\ud800", "password": "my secret"}):
        r = client.post("/api/login", content=json.dumps(body), headers={**ORIGIN, "Content-Type": "application/json"})
        assert r.status_code in (401, 422) and "secret" not in r.text and set(r.json()) == {"error"}


def test_a_broken_host_is_refused(client):
    assert client.get("/health", headers={"Host": "["}).status_code == 400


def test_health_reports_a_broken_database_to_a_signed_in_browser_too(client, db):
    sign_in(client)
    with connect(db) as con:
        con.execute("ALTER TABLE sessions RENAME TO gone")
        con.execute("ALTER TABLE messages RENAME TO gone2")
    assert client.get("/health").status_code == 503


def test_a_new_login_ends_the_session_it_replaces(client, db):
    sign_in(client)
    old = client.cookies["session"]
    sign_in(client, "מיכל")
    assert auth.clerk_of(db, old, datetime.now(timezone.utc)) is None and auth.clerk_of(db, client.cookies["session"], datetime.now(timezone.utc)) == "מיכל"


def test_live_mode_needs_its_own_password(monkeypatch):
    monkeypatch.setattr("app.config.load_dotenv", lambda *a: None)
    monkeypatch.setenv("LLM_MODE", "live")
    for value in ("", "  ", "short", "zmiron-demo"):
        monkeypatch.setenv("APP_PASSWORD", value)
        with pytest.raises(ValueError, match="APP_PASSWORD"):
            load_settings()
    monkeypatch.setenv("APP_PASSWORD", "long enough")
    assert load_settings().password == "long enough"
    monkeypatch.delenv("APP_PASSWORD")
    monkeypatch.setenv("LLM_MODE", "replay")
    assert load_settings().password == "zmiron-demo"


def test_the_page_may_not_use_the_camera_or_the_microphone(client):
    assert "microphone=()" in client.get("/").headers["Permissions-Policy"]

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import __main__ as entry
from app.config import load_settings
from app.db import connect, init_db


def test_health_reports_database_and_mode(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok", "worker": "ok", "mode": "off"}


def test_missing_database_is_created_at_start(client, settings):
    assert settings.db_path.exists()


def test_health_is_503_when_the_database_is_broken(client, settings):
    with connect(settings.db_path) as con:
        con.execute("ALTER TABLE messages RENAME TO gone")
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["database"] == "error"


def test_starting_again_keeps_the_data(settings):
    init_db(settings.db_path)
    with connect(settings.db_path) as con:
        con.execute("INSERT INTO clerks (name) VALUES ('דנה')")
    init_db(settings.db_path)
    with connect(settings.db_path) as con:
        assert con.execute("SELECT count(*) FROM clerks").fetchone()[0] == 1


def test_an_error_rolls_back(settings):
    init_db(settings.db_path)
    with pytest.raises(RuntimeError):
        with connect(settings.db_path) as con:
            con.execute("INSERT INTO clerks (name) VALUES ('דנה')")
            raise RuntimeError
    with connect(settings.db_path) as con:
        assert con.execute("SELECT count(*) FROM clerks").fetchone()[0] == 0


@pytest.mark.parametrize("sql", [
    "UPDATE audit_log SET clerk = 'x'",
    "DELETE FROM audit_log",
    "INSERT OR REPLACE INTO audit_log (id, at, clerk, action) VALUES (1, '2026-12-02', 'x', 'y')",
])
def test_audit_log_is_append_only(settings, sql):
    init_db(settings.db_path)
    with connect(settings.db_path) as con:
        con.execute("INSERT INTO audit_log (at, clerk, action) VALUES ('2026-12-01', 'דנה', 'approve')")
    with pytest.raises(sqlite3.IntegrityError, match="append only"):
        with connect(settings.db_path) as con:
            con.execute(sql)


def test_a_line_with_an_unknown_product_is_refused(settings):
    init_db(settings.db_path)
    with connect(settings.db_path) as con:
        con.execute("INSERT INTO messages (id, external_id, phone, kind, received_at) VALUES (1, 'm1', '0', 'text', '2026-12-01')")
        con.execute("INSERT INTO drafts (id, message_id) VALUES (1, 1)")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with connect(settings.db_path) as con:
            con.execute("INSERT INTO draft_lines (draft_id, words, sku, colour, origin) VALUES (1, 'x', 'NOPE', 'red', 'written')")


def test_only_one_of_many_threads_claims_a_message(settings):
    init_db(settings.db_path)
    with connect(settings.db_path) as con:
        con.execute("INSERT INTO messages (id, external_id, phone, kind, received_at) VALUES (1, 'm1', '0', 'text', '2026-12-01')")
    start = threading.Barrier(4)

    def claim(_):
        start.wait()
        with connect(settings.db_path, write=True) as con:
            if con.execute("SELECT status FROM messages WHERE id = 1").fetchone()["status"] != "queued":
                return False
            time.sleep(0.05)  # widen the gap between reading and writing
            con.execute("UPDATE messages SET status = 'processing' WHERE id = 1")
            return True

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(claim, range(4))) == 1


def test_api_pages_are_closed(client):
    client.post("/api/login", json={"name": "דנה", "password": "test-password"}, headers={"Origin": "http://127.0.0.1:8000"})
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_server_listens_on_this_computer_only(monkeypatch):
    seen = {}
    monkeypatch.setattr(entry, "create_app", lambda: "app")
    monkeypatch.setattr(entry.uvicorn, "run", lambda app, **kw: seen.update(kw))
    entry.main()
    assert seen["host"] == "127.0.0.1"


def test_unknown_model_mode_is_refused(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "demo")
    with pytest.raises(ValueError, match="LLM_MODE"):
        load_settings()

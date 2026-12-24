import sqlite3

import pytest

from app.__main__ import HOST
from app.config import load_settings
from app.db import connect, init_db


def test_health_reports_database_and_mode(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok", "mode": "off"}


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


@pytest.mark.parametrize("sql", ["UPDATE audit_log SET clerk = 'x'", "DELETE FROM audit_log"])
def test_audit_log_is_append_only(settings, sql):
    init_db(settings.db_path)
    with connect(settings.db_path) as con:
        con.execute("INSERT INTO audit_log (at, clerk, action) VALUES ('2026-12-01', 'דנה', 'approve')")
    with pytest.raises(sqlite3.IntegrityError, match="append only"):
        with connect(settings.db_path) as con:
            con.execute(sql)


def test_api_pages_are_closed(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_server_listens_on_this_computer_only():
    assert HOST == "127.0.0.1"


def test_unknown_model_mode_is_refused(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "demo")
    with pytest.raises(ValueError, match="LLM_MODE"):
        load_settings()

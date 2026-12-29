"""SQLite schema and connections. Tables follow docs/04-architecture.md section 3.

Money is in agorot. Times are UTC ISO strings. Lines and notes are replaced when a draft is computed again;
AUTOINCREMENT never gives their ids to new ones, because the audit log names them (R-11).
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, unit TEXT NOT NULL,
    price INTEGER NOT NULL CHECK (price > 0), active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)));
CREATE TABLE IF NOT EXISTS product_aliases (
    sku TEXT NOT NULL REFERENCES products(sku), alias TEXT NOT NULL, PRIMARY KEY (sku, alias));
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY, priority_code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    branch TEXT, agent TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customer_phones (
    phone TEXT NOT NULL, customer_id INTEGER NOT NULL REFERENCES customers(id),
    PRIMARY KEY (phone, customer_id));
CREATE TABLE IF NOT EXISTS clerks (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS nicknames (
    customer_id INTEGER NOT NULL REFERENCES customers(id), text TEXT NOT NULL,
    sku TEXT NOT NULL REFERENCES products(sku), clerk TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (customer_id, text));
CREATE TABLE IF NOT EXISTS past_orders (
    id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), ordered_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS past_orders_by_customer ON past_orders (customer_id, ordered_at);
CREATE TABLE IF NOT EXISTS past_order_lines (
    order_id INTEGER NOT NULL REFERENCES past_orders(id), sku TEXT NOT NULL REFERENCES products(sku),
    quantity REAL NOT NULL CHECK (quantity > 0), PRIMARY KEY (order_id, sku));
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, external_id TEXT NOT NULL UNIQUE, phone TEXT NOT NULL,
    chosen_customer_id INTEGER REFERENCES customers(id),
    kind TEXT NOT NULL CHECK (kind IN ('text', 'audio')), text TEXT, audio_path TEXT, transcript TEXT,
    reader_json TEXT, received_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'transcribing', 'processing', 'ready', 'approved', 'manual')),
    reason TEXT);
CREATE INDEX IF NOT EXISTS messages_by_status ON messages (status, id);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL UNIQUE REFERENCES messages(id),
    customer_id INTEGER REFERENCES customers(id),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'stale', 'approved')),
    version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS draft_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT, draft_id INTEGER NOT NULL REFERENCES drafts(id), words TEXT NOT NULL,
    sku TEXT REFERENCES products(sku), quantity REAL,
    colour TEXT NOT NULL CHECK (colour IN ('green', 'yellow', 'red')), reason TEXT,
    candidates TEXT NOT NULL DEFAULT '[]', origin TEXT NOT NULL, said_unit TEXT, said_quantity REAL,
    confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)));
CREATE TABLE IF NOT EXISTS draft_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, draft_id INTEGER NOT NULL REFERENCES drafts(id), text TEXT NOT NULL,
    must_confirm INTEGER NOT NULL DEFAULT 0 CHECK (must_confirm IN (0, 1)),
    confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)));
CREATE TABLE IF NOT EXISTS exports (
    draft_id INTEGER PRIMARY KEY REFERENCES drafts(id), clerk TEXT NOT NULL, approved_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done')), file TEXT);
CREATE TABLE IF NOT EXISTS closed_messages (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id), kind TEXT NOT NULL CHECK (kind IN ('typed', 'handled')),
    clerk TEXT NOT NULL, at TEXT NOT NULL, reopened INTEGER NOT NULL DEFAULT 0 CHECK (reopened IN (0, 1)),
    changes INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, clerk TEXT NOT NULL, action TEXT NOT NULL,
    draft_id INTEGER, before TEXT, after TEXT);
CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit_log is append only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit_log is append only'); END;
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, step TEXT NOT NULL, model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL, tokens_out INTEGER NOT NULL, cost_usd REAL NOT NULL,
    ms INTEGER NOT NULL, ok INTEGER NOT NULL CHECK (ok IN (0, 1)));
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, clerk TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_failures (name TEXT NOT NULL, at TEXT NOT NULL);
"""


def is_closed(con, message_id: int) -> bool:
    """R-21: typed into Priority by hand, or handled, and not put back since."""
    return con.execute("SELECT 1 FROM closed_messages WHERE message_id = ? AND reopened = 0", (message_id,)).fetchone() is not None


@contextmanager
def connect(path: Path, write: bool = False):
    """One short connection: commits on success, rolls back on an error, always closes.

    Use write=True whenever a write depends on something read here first. It takes the
    write lock before the read, so two threads can never act on the same old state.
    """
    con = sqlite3.connect(path, timeout=10)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        # Without this, INSERT OR REPLACE would skip the audit log's delete trigger.
        con.execute("PRAGMA recursive_triggers = ON")
        with con:
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
    finally:
        con.close()


def init_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)

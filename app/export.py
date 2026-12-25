"""One approved draft -> one order for Priority, simulated as a file (R-01, R-09, R-10).

Approval and export are two steps. `approve` checks everything and writes "pending" in one transaction; `export_order`
writes the file. Whatever stops the second step, `export_pending` finishes it later, and the file name comes from
the approval, so a repeated step writes the same file and never a second order.
"""
import json
import logging
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.corrections import Refused, audit, changed, open_draft
from app.db import connect
from app.llm import utc_text
from app.near import tell_approved
from app.rules import GREEN, RED, quantity_ok

log = logging.getLogger(__name__)
RETRY_SECONDS = 30
_one_at_a_time = threading.Lock()  # the approval and the retry thread must not write the same order together


def why_not(con, draft: sqlite3.Row) -> str | None:
    """R-09: what still blocks the approval, or None."""
    lines = con.execute("SELECT l.*, p.unit, p.active FROM draft_lines l LEFT JOIN products p ON p.sku = l.sku WHERE l.draft_id = ?",
                        (draft["id"],)).fetchall()
    if draft["customer_id"] is None:
        return "צריך לבחור לקוח"
    if not lines:
        return "אין שורות בהזמנה"
    if any(line["colour"] == RED or not line["active"] or line["quantity"] is None or not quantity_ok(line["quantity"], line["unit"])
           for line in lines):
        return "נשארו שורות להשלים"
    if any(line["colour"] != GREEN and not line["confirmed"] for line in lines):
        return "נשארו שורות לבדיקה"
    if con.execute("SELECT 1 FROM draft_notes WHERE draft_id = ? AND must_confirm = 1 AND confirmed = 0", (draft["id"],)).fetchone():
        return "נשארו הערות לבדיקה"
    return None


def approve(db_path: Path, folder: Path, clerk: str, draft_id: int, version: int) -> bool:
    """Returns whether the file is already written; if not, it is retried in the background."""
    with connect(db_path, write=True) as con:
        draft = open_draft(con, draft_id, version)
        problem = why_not(con, draft)
        if problem:
            raise Refused(422, problem)
        con.execute("INSERT INTO exports (draft_id, clerk, approved_at) VALUES (?, ?, ?)",
                    (draft_id, clerk, utc_text(datetime.now(timezone.utc))))
        con.execute("UPDATE drafts SET status = 'approved' WHERE id = ?", (draft_id,))
        con.execute("UPDATE messages SET status = 'approved' WHERE id = ?", (draft["message_id"],))
        audit(con, clerk, "approve", draft_id, None, {"version": version})
        changed(con, draft_id)
        tell_approved(con, con.execute("SELECT * FROM messages WHERE id = ?", (draft["message_id"],)).fetchone())
    return try_export(db_path, folder, draft_id)


def order_of(con, draft_id: int) -> tuple[str, dict]:
    """The file name and the content. Field names from Priority's public documentation of ORDERS."""
    head = con.execute("SELECT e.clerk, e.approved_at, c.priority_code, m.external_id FROM exports e JOIN drafts d ON d.id = e.draft_id"
                       " JOIN customers c ON c.id = d.customer_id JOIN messages m ON m.id = d.message_id WHERE e.draft_id = ?",
                       (draft_id,)).fetchone()
    lines = con.execute("SELECT sku, quantity FROM draft_lines WHERE draft_id = ? ORDER BY id", (draft_id,)).fetchall()
    stamp = "".join(c for c in head["approved_at"] if c.isdigit())[:14]
    return f"order-{stamp}-{draft_id:06}.json", {
        "ORDERS": {
            "CUSTNAME": head["priority_code"],
            "ORDERITEMS_SUBFORM": [{"PARTNAME": line["sku"], "TQUANT": line["quantity"]} for line in lines],
        },
        "approval": {"draft": draft_id, "clerk": head["clerk"], "approved_at": head["approved_at"], "message": head["external_id"]},
    }


def export_order(db_path: Path, folder: Path, draft_id: int) -> None:
    with _one_at_a_time:
        write_order(db_path, folder, draft_id)


def write_order(db_path: Path, folder: Path, draft_id: int) -> None:
    with connect(db_path) as con:
        if con.execute("SELECT status FROM exports WHERE draft_id = ?", (draft_id,)).fetchone()["status"] == "done":
            return  # written meanwhile; Priority may have taken the file already
        name, order = order_of(con, draft_id)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{name}.{uuid.uuid4().hex}.part"
    try:
        with open(part, "w", encoding="utf-8") as file:
            json.dump(order, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(part, folder / name)  # a reader sees the whole file or none
    finally:
        part.unlink(missing_ok=True)
    with connect(db_path) as con:
        con.execute("UPDATE exports SET status = 'done', file = ? WHERE draft_id = ?", (name, draft_id))


def try_export(db_path: Path, folder: Path, draft_id: int) -> bool:
    try:
        export_order(db_path, folder, draft_id)
        return True
    except (OSError, sqlite3.Error) as error:
        log.error("export of draft %s failed, it will be retried: %s", draft_id, type(error).__name__)
        return False


def export_pending(db_path: Path, folder: Path) -> int:
    """Finish what a crash or a full disk left behind. Returns how many are still waiting."""
    with connect(db_path) as con:
        waiting = [row["draft_id"] for row in con.execute("SELECT draft_id FROM exports WHERE status = 'pending' ORDER BY draft_id")]
    return sum(not try_export(db_path, folder, draft_id) for draft_id in waiting)


class Exporter:
    """Retries every 30 seconds, starting when the server starts."""

    def __init__(self, db_path: Path, folder: Path):
        self.db_path, self.folder = db_path, folder
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="exporter", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def alive(self) -> bool:
        return self._thread.is_alive()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                export_pending(self.db_path, self.folder)
            except Exception as error:
                log.error("exporter: %s", type(error).__name__)
            self._stop.wait(RETRY_SECONDS)

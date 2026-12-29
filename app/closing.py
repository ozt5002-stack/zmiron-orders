"""R-21: a message that a clerk typed into Priority herself, or handled, is closed so that nobody approves it again.

The status of the message does not change. A row that is not `reopened` closes it; putting it back only marks the row,
so the draft is still there, and the note about who had typed it comes back also when the draft is computed again.
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.corrections import Refused, audit, changed
from app.db import connect
from app.llm import utc_text
from app.near import tell
from app.rules import typed_before

NOT_ORDER = "not an order"


def message_seen(con, message_id: int, version: int | None, closings: int) -> sqlite3.Row:
    """The message, if nothing changed since the clerk saw it: the draft `version` (None: it had no draft), and how many times
    it had been closed or put back, because a message without a draft has no version of its own."""
    row = con.execute("SELECT m.*, d.id AS draft_id, d.version, k.kind AS closed_kind, k.clerk AS closed_by, k.reopened, coalesce(k.changes, 0) AS closings FROM messages m"
                      " LEFT JOIN drafts d ON d.message_id = m.id LEFT JOIN closed_messages k ON k.message_id = m.id WHERE m.id = ?",
                      (message_id,)).fetchone()
    if row is None:
        raise Refused(404, "ההודעה לא נמצאה")
    if row["status"] == "approved":
        raise Refused(409, "ההזמנה כבר אושרה")
    if row["status"] not in ("ready", "manual"):
        raise Refused(409, "ההודעה בעיבוד, עוד רגע אפשר לסגור אותה")
    if (row["version"], row["closings"]) != (version, closings):
        raise Refused(409, "ההודעה השתנתה בינתיים. היא נטענה מחדש, כדאי לבדוק שוב")
    return row


def close(db_path: Path, clerk: str, message_id: int, version: int | None, closings: int, kind: str) -> None:
    with connect(db_path, write=True) as con:
        message = message_seen(con, message_id, version, closings)
        if message["closed_kind"] and not message["reopened"]:
            raise Refused(409, "ההודעה כבר נסגרה")
        if kind == "handled" and message["reason"] != NOT_ORDER:
            raise Refused(422, "רק הודעה שאינה הזמנה אפשר לסמן כטופלה")
        if message["closed_by"]:  # it was closed before: that note speaks about the earlier time
            con.execute("DELETE FROM draft_notes WHERE draft_id = ? AND text = ?",
                        (message["draft_id"], typed_before(message["closed_by"]).text))
        con.execute("INSERT INTO closed_messages (message_id, kind, clerk, at) VALUES (?, ?, ?, ?) ON CONFLICT (message_id) DO UPDATE"
                    " SET kind = excluded.kind, clerk = excluded.clerk, at = excluded.at, reopened = 0, changes = changes + 1",
                    (message_id, kind, clerk, utc_text(datetime.now(timezone.utc))))
        audit(con, clerk, "close message", message["draft_id"], None, {"message": message_id, "kind": kind})
        if message["draft_id"]:
            changed(con, message["draft_id"])
        if kind == "typed":
            tell(con, message, "typed")


def reopen(db_path: Path, clerk: str, message_id: int, version: int | None, closings: int) -> None:
    with connect(db_path, write=True) as con:
        message = message_seen(con, message_id, version, closings)
        if not message["closed_kind"] or message["reopened"]:
            raise Refused(409, "ההודעה כבר ברשימה לטיפול")
        con.execute("UPDATE closed_messages SET reopened = 1, changes = changes + 1 WHERE message_id = ?", (message_id,))
        audit(con, clerk, "reopen message", message["draft_id"],
              {"message": message_id, "kind": message["closed_kind"], "clerk": message["closed_by"]}, None)
        if message["draft_id"]:
            if message["closed_kind"] == "typed":
                add_note(con, message["draft_id"], message["closed_by"])
            changed(con, message["draft_id"])
        if message["closed_kind"] == "typed":
            tell(con, message, None if message["reason"] == NOT_ORDER else "open")


def add_note(con, draft_id: int, clerk: str) -> None:
    note = typed_before(clerk)
    con.execute("INSERT INTO draft_notes (draft_id, text, must_confirm) VALUES (?, ?, ?)", (draft_id, note.text, note.must_confirm))


def note_again(con, message_id: int, draft_id: int) -> None:
    """The draft was computed again and its notes are new: was this order typed by hand before?"""
    row = con.execute("SELECT clerk FROM closed_messages WHERE message_id = ? AND kind = 'typed' AND reopened = 1", (message_id,)).fetchone()
    if row:
        add_note(con, draft_id, row["clerk"])

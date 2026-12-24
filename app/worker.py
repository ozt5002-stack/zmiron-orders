"""Process queued messages in the background: read, match, choose, build the draft (architecture section 2).

Whatever goes wrong, the message ends in `manual` with its original text, never lost (R-18).
"""
import json
import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from app.basket import load_history
from app.chooser import choose
from app.db import connect
from app.llm import Llm, NoAnswer
from app.matcher import customers_by_phone, find_products, load_catalogue, load_nicknames
from app.reader import Reading, read
from app.rules import Draft, build, is_near, know_customer, near_note

log = logging.getLogger(__name__)
IDLE_SECONDS = 1.0

MANUAL_TEXT = {  # messages.reason -> what the clerk reads
    "not an order": "לא הזמנה, לטיפול ידני",
    "no usual basket": 'ביקשו "כרגיל" ואין סל קבוע ללקוח הזה, להקלדה ידנית',
    "nothing to order": "לא נמצאו מוצרים בהודעה, להקלדה ידנית",
    "off": "המודל כבוי, להקלדה ידנית",
    "no_recording": "אין תשובה מוקלטת במצב הדגמה, להקלדה ידנית",
    "cap": "התקציב היומי נגמר, להקלדה ידנית",
    "failed": "להקלדה ידנית",
    "recording": "להאזין ולהקליד ידנית",
}


def recover(db_path: Path) -> int:
    """At start: what was being worked on when the server stopped goes back to the queue."""
    with connect(db_path, write=True) as con:
        return con.execute("UPDATE messages SET status = 'queued' WHERE status IN ('transcribing', 'processing')").rowcount


def give_up(db_path: Path) -> None:
    """A message is still in `processing` although nobody works on it: its result could not be stored.

    It goes to a clerk and not back to the queue, or a full disk would pay for the same model call again and again.
    """
    with connect(db_path, write=True) as con:
        for row in con.execute("SELECT id FROM messages WHERE status = 'processing'").fetchall():
            set_manual(con, row["id"], "failed")


def claim(db_path: Path) -> sqlite3.Row | None:
    """Take the oldest message that is ready for reading. Two workers can never take the same one."""
    with connect(db_path, write=True) as con:
        return con.execute(
            "UPDATE messages SET status = 'processing', reason = NULL WHERE id ="
            " (SELECT id FROM messages WHERE status = 'queued' ORDER BY id LIMIT 1) RETURNING *").fetchone()


def process_next(db_path: Path, llm: Llm) -> int | None:
    """Handle one message. Returns its id, or None when the queue is empty."""
    message = claim(db_path)
    if message is None:
        return None
    try:
        make_draft(db_path, llm, message)
    except NoAnswer as error:
        to_manual(db_path, message["id"], error.code)
    except Exception as error:  # the type only: the text of an error may quote the message
        log.error("message %s failed: %s", message["id"], type(error).__name__)
        to_manual(db_path, message["id"], "failed")
    return message["id"]


def make_draft(db_path: Path, llm: Llm, message: sqlite3.Row) -> None:
    text = message["text"] if message["kind"] == "text" else message["transcript"]
    if not (text or "").strip():
        return to_manual(db_path, message["id"], "recording" if message["kind"] == "audio" else "nothing to order")
    if message["reader_json"]:  # the clerk chose another customer: the words are the same
        reading = Reading.model_validate_json(message["reader_json"])
    else:
        reading = read(llm, text)
        with connect(db_path) as con:
            con.execute("UPDATE messages SET reader_json = ? WHERE id = ?", (reading.model_dump_json(), message["id"]))

    at = datetime.fromisoformat(message["received_at"])
    with connect(db_path) as con:
        catalogue = load_catalogue(con)
        customer_id = customer_of(con, message)
        customer = know_customer(load_history(con, customer_id, at), at) if customer_id else None
        nicknames = load_nicknames(con, customer_id) if customer_id else {}
    bought = set(customer.largest) if customer else set()
    lines = [(line, find_products(catalogue, line.words, line.hebrew, nicknames, bought))
             for line in reading.lines if line.action == "add"]
    # No model call for a message that cannot become a draft.
    choices = choose(llm, catalogue, lines) if reading.kind != "not_order" else []
    adds = [(line, match, choice) for (line, match), choice in zip(lines, choices)]

    with connect(db_path, write=True) as con:
        others = near_messages(con, message, customer_id)
        near = "open" if any(o["status"] != "approved" for o in others) else "approved" if others else None
        draft = build(reading, adds, text, catalogue, customer, near, nicknames)
        if draft.manual:
            return set_manual(con, message["id"], draft.manual)
        save_draft(con, message["id"], customer_id, draft)
        for other in others:
            if other["status"] == "ready":
                add_near_note(con, other["draft_id"])


def customer_of(con, message) -> int | None:
    """R-02: the clerk's choice, or the only customer with this phone."""
    if message["chosen_customer_id"]:
        return message["chosen_customer_id"]
    found = customers_by_phone(con, message["phone"])
    return found[0] if len(found) == 1 else None


def near_messages(con, message, customer_id: int | None) -> list[sqlite3.Row]:
    """R-10: other orders of the same customer within 2 hours. An unknown customer is compared by phone."""
    at = datetime.fromisoformat(message["received_at"])
    rows = con.execute(
        "SELECT m.status, m.received_at, d.id AS draft_id FROM messages m JOIN drafts d ON d.message_id = m.id"
        " WHERE m.id != ? AND m.status IN ('ready', 'approved')"
        " AND CASE WHEN ? IS NULL OR d.customer_id IS NULL THEN m.phone = ? ELSE d.customer_id = ? END",
        (message["id"], customer_id, message["phone"], customer_id))
    return [row for row in rows if is_near(at, datetime.fromisoformat(row["received_at"]))]


def save_draft(con, message_id: int, customer_id: int | None, draft: Draft) -> None:
    """One draft row for the life of a message: computing again keeps its id and raises its version."""
    draft_id = con.execute(
        "INSERT INTO drafts (message_id, customer_id) VALUES (?, ?) ON CONFLICT (message_id) DO UPDATE"
        " SET customer_id = excluded.customer_id, status = 'open', version = version + 1 RETURNING id",
        (message_id, customer_id)).fetchone()["id"]
    con.execute("DELETE FROM draft_lines WHERE draft_id = ?", (draft_id,))
    con.execute("DELETE FROM draft_notes WHERE draft_id = ?", (draft_id,))
    con.executemany(
        "INSERT INTO draft_lines (draft_id, words, sku, quantity, colour, reason, candidates, origin, said_unit)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(draft_id, line.words, line.sku, line.quantity, line.colour, " · ".join(text for _, text in line.why) or None,
          json.dumps(line.candidates), line.origin, line.said_unit) for line in draft.lines])
    con.executemany("INSERT INTO draft_notes (draft_id, text, must_confirm) VALUES (?, ?, ?)",
                    [(draft_id, note.text, note.must_confirm) for note in draft.notes])
    con.execute("UPDATE messages SET status = 'ready', reason = NULL WHERE id = ?", (message_id,))


def add_near_note(con, draft_id: int) -> None:
    note = near_note("open")
    if con.execute("SELECT 1 FROM draft_notes WHERE draft_id = ? AND text = ?", (draft_id, note.text)).fetchone():
        return
    con.execute("INSERT INTO draft_notes (draft_id, text, must_confirm) VALUES (?, ?, 1)", (draft_id, note.text))
    con.execute("UPDATE drafts SET version = version + 1 WHERE id = ?", (draft_id,))


def to_manual(db_path: Path, message_id: int, reason: str) -> None:
    with connect(db_path, write=True) as con:
        set_manual(con, message_id, reason)


def set_manual(con, message_id: int, reason: str) -> None:
    con.execute("UPDATE messages SET status = 'manual', reason = ? WHERE id = ?", (reason, message_id))
    # An earlier draft belongs to the previous customer: shown, never approved.
    con.execute("UPDATE drafts SET status = 'stale', version = version + 1 WHERE message_id = ?", (message_id,))


class Worker:
    """One thread that empties the queue. `wake` makes it look at once instead of within a second."""

    def __init__(self, db_path: Path, llm: Llm):
        self.db_path, self.llm = db_path, llm
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, name="worker", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def alive(self) -> bool:
        return self._thread.is_alive()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                give_up(self.db_path)
                while not self._stop.is_set() and process_next(self.db_path, self.llm) is not None:
                    pass
            except Exception as error:  # the database itself failed; give_up() catches the message later
                log.error("worker: %s", type(error).__name__)
            self._wake.wait(IDLE_SECONDS)

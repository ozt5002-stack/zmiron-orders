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
from app.closing import note_again
from app.db import connect
from app.llm import Llm, NoAnswer
from app.matcher import find_products, load_catalogue, load_nicknames
from app.near import customer_of, neighbours, states, warn_others
from app.reader import Reading, read
from app.rules import Draft, build, know_customer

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


def give_up(db_path: Path, status: str = "processing", reason: str = "failed") -> None:
    """A message is still in this status although nobody works on it: its result could not be stored.

    It goes to a clerk and not back to the queue, or a full disk would pay for the same model call again and again.
    """
    with connect(db_path) as con:
        stuck = con.execute("SELECT * FROM messages WHERE status = ?", (status,)).fetchall()
    for row in stuck:
        try:
            to_manual(db_path, row, reason, status)
        except Exception as error:  # at least the message itself must reach a clerk
            log.error("message %s: %s", row["id"], type(error).__name__)
            with connect(db_path, write=True) as con:
                set_manual(con, row["id"], reason)


def claim(db_path: Path) -> sqlite3.Row | None:
    """Take the oldest message that is ready for reading. Two workers can never take the same one."""
    with connect(db_path, write=True) as con:
        return con.execute(
            "UPDATE messages SET status = 'processing', reason = NULL WHERE id ="
            " (SELECT id FROM messages WHERE status = 'queued' AND (kind = 'text' OR transcript IS NOT NULL) ORDER BY id LIMIT 1) RETURNING *").fetchone()


def process_next(db_path: Path, llm: Llm) -> int | None:
    """Handle one message. Returns its id, or None when the queue is empty."""
    message = claim(db_path)
    if message is None:
        return None
    try:
        make_draft(db_path, llm, message)
    except NoAnswer as error:
        to_manual(db_path, message, error.code)
    except Exception as error:  # the type only: the text of an error may quote the message
        log.error("message %s failed: %s", message["id"], type(error).__name__)
        to_manual(db_path, message, "failed")
    return message["id"]


def make_draft(db_path: Path, llm: Llm, message: sqlite3.Row) -> None:
    text = message["text"] if message["kind"] == "text" else message["transcript"]
    if not (text or "").strip():
        return to_manual(db_path, message, "recording" if message["kind"] == "audio" else "nothing to order")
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
        if not still_mine(con, message["id"]):
            return
        draft = build(reading, adds, text, catalogue, customer, states(neighbours(con, message)), nicknames)
        if draft.manual:
            return finish_manual(con, message, draft.manual)
        save_draft(con, message["id"], customer_id, draft)
        warn_others(con, message)


def still_mine(con, message_id: int, status: str = "processing") -> bool:
    """A second server that was started by mistake may have handled the message already."""
    return con.execute("SELECT 1 FROM messages WHERE id = ? AND status = ?", (message_id, status)).fetchone() is not None


def save_draft(con, message_id: int, customer_id: int | None, draft: Draft) -> None:
    """One draft row for the life of a message: computing again keeps its id and raises its version."""
    draft_id = con.execute(
        "INSERT INTO drafts (message_id, customer_id) VALUES (?, ?) ON CONFLICT (message_id) DO UPDATE"
        " SET customer_id = excluded.customer_id, status = 'open', version = version + 1 RETURNING id",
        (message_id, customer_id)).fetchone()["id"]
    con.execute("DELETE FROM draft_lines WHERE draft_id = ?", (draft_id,))
    con.execute("DELETE FROM draft_notes WHERE draft_id = ?", (draft_id,))
    con.executemany(
        "INSERT INTO draft_lines (draft_id, words, sku, quantity, colour, reason, candidates, origin, said_unit, said_quantity)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(draft_id, line.words, line.sku, line.quantity, line.colour, " · ".join(text for _, text in line.why) or None,
          json.dumps(line.candidates), line.origin, line.said_unit, line.said_quantity) for line in draft.lines])
    con.executemany("INSERT INTO draft_notes (draft_id, text, must_confirm) VALUES (?, ?, ?)",
                    [(draft_id, note.text, note.must_confirm) for note in draft.notes])
    note_again(con, message_id, draft_id)
    con.execute("UPDATE messages SET status = 'ready', reason = NULL WHERE id = ?", (message_id,))


def to_manual(db_path: Path, message, reason: str, status: str = "processing") -> None:
    with connect(db_path, write=True) as con:
        if still_mine(con, message["id"], status):
            finish_manual(con, message, reason)


def finish_manual(con, message, reason: str) -> None:
    """It may be the same order as an open draft, so that draft must ask (R-10)."""
    set_manual(con, message["id"], reason)
    warn_others(con, message, counts=reason != "not an order")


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

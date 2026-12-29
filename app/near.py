"""R-10: messages of one customer within 2 hours warn each other. They are never merged."""
import sqlite3
from datetime import datetime, timedelta

from app.llm import utc_text
from app.matcher import customers_by_phone
from app.rules import NEAR, is_near, near_note

TEXTS = {state: near_note(state).text for state in ("open", "approved", "typed")}


def customer_of(con, message) -> int | None:
    """R-02: the clerk's choice, or the only customer with this phone."""
    if message["chosen_customer_id"]:
        return message["chosen_customer_id"]
    found = customers_by_phone(con, message["phone"])
    return found[0] if len(found) == 1 else None


def neighbours(con, message, waiting: bool = False) -> list[sqlite3.Row]:
    """Other orders near this one. A message that waits for typing by hand counts: it may be the same order.

    Each row says in `typed` whether a clerk typed it by hand (R-21).
    A message that is not an order does not count, unless a clerk typed it as one; and one that is still in the queue only when asked for with
    `waiting`. While one of the two customers is unknown, the phones are compared.
    """
    at, slack = datetime.fromisoformat(message["received_at"]), NEAR + timedelta(minutes=1)
    mine, found = customer_of(con, message), []
    for other in con.execute(
            "SELECT m.*, k.message_id IS NOT NULL AS typed FROM messages m"
            " LEFT JOIN closed_messages k ON k.message_id = m.id AND k.kind = 'typed' AND k.reopened = 0"
            " WHERE m.id != ? AND (? OR m.status IN ('ready', 'approved', 'manual')) AND (m.reason IS NOT 'not an order' OR k.message_id IS NOT NULL)"
            " AND m.received_at BETWEEN ? AND ? ORDER BY m.id",
            (message["id"], waiting, utc_text(at - slack), utc_text(at + slack))).fetchall():
        theirs = customer_of(con, other)
        same = mine == theirs if mine and theirs else message["phone"] == other["phone"]
        if same and is_near(at, datetime.fromisoformat(other["received_at"])):
            found.append(other)
    return found


def states(others: list[sqlite3.Row]) -> tuple[str, ...]:
    found = {"approved" if other["status"] == "approved" else "typed" if other["typed"] else "open" for other in others}
    return tuple(state for state in TEXTS if state in found)


def warn_others(con, message, counts: bool = True) -> None:
    """After a message was handled: every open draft near it asks again, also when a clerk confirmed an earlier note.

    A draft whose note was about this message, and which is not near it any more, is checked again.
    counts: False for a message that is not an order.
    """
    now = {other["id"] for other in neighbours(con, message)} if counts else set()
    at, slack = datetime.fromisoformat(message["received_at"]), NEAR + timedelta(minutes=1)
    rows = con.execute("SELECT m.*, d.id AS draft_id FROM messages m JOIN drafts d ON d.message_id = m.id"
                       " WHERE m.status = 'ready' AND m.id != ? AND m.received_at BETWEEN ? AND ?",
                       (message["id"], utc_text(at - slack), utc_text(at + slack))).fetchall()
    for other in rows:
        draft_id = other["draft_id"]
        notes = {r["text"] for r in con.execute("SELECT text FROM draft_notes WHERE draft_id = ?", (draft_id,))} & set(TEXTS.values())
        if other["id"] in now:
            ask(con, draft_id, "open")
        elif TEXTS["open"] in notes and "open" not in (left := states(neighbours(con, other, waiting=True))):
            con.execute("DELETE FROM draft_notes WHERE draft_id = ? AND text = ?", (draft_id, TEXTS["open"]))
            for state in left:
                if TEXTS[state] not in notes:
                    ask(con, draft_id, state)
        else:
            continue
        con.execute("UPDATE drafts SET version = version + 1 WHERE id = ?", (draft_id,))


def tell(con, message, state: str | None) -> None:
    """After an approval, a closing or a putting back: every open draft near it asks again, and says what this message is now.

    state: None when the message does not count any more. Notes that are true for no message near it go away.
    """
    for other in neighbours(con, message):
        draft = con.execute("SELECT id FROM drafts WHERE message_id = ?", (other["id"],)).fetchone()
        if other["status"] != "ready" or draft is None:
            continue
        left = states(neighbours(con, other, waiting=True))
        for gone in {"open", "typed"} - set(left):
            con.execute("DELETE FROM draft_notes WHERE draft_id = ? AND text = ?", (draft["id"], TEXTS[gone]))
        if state:
            ask(con, draft["id"], state)
        con.execute("UPDATE drafts SET version = version + 1 WHERE id = ?", (draft["id"],))


def ask(con, draft_id: int, state: str) -> None:
    if not con.execute("UPDATE draft_notes SET confirmed = 0 WHERE draft_id = ? AND text = ?", (draft_id, TEXTS[state])).rowcount:
        con.execute("INSERT INTO draft_notes (draft_id, text, must_confirm) VALUES (?, ?, 1)", (draft_id, TEXTS[state]))

"""R-10: messages of one customer within 2 hours warn each other. They are never merged."""
import sqlite3
from datetime import datetime, timedelta

from app.llm import utc_text
from app.matcher import customers_by_phone
from app.rules import NEAR, is_near, near_note

TEXTS = {state: near_note(state).text for state in ("open", "approved")}


def customer_of(con, message) -> int | None:
    """R-02: the clerk's choice, or the only customer with this phone."""
    if message["chosen_customer_id"]:
        return message["chosen_customer_id"]
    found = customers_by_phone(con, message["phone"])
    return found[0] if len(found) == 1 else None


def neighbours(con, message) -> list[sqlite3.Row]:
    """Other orders near this one. A message that waits for typing by hand counts: it may be the same order.

    A message that is not an order does not count. While one of the two customers is unknown, the phones are compared.
    """
    at, slack = datetime.fromisoformat(message["received_at"]), NEAR + timedelta(minutes=1)
    mine, found = customer_of(con, message), []
    for other in con.execute(
            "SELECT * FROM messages WHERE id != ? AND status IN ('ready', 'approved', 'manual') AND reason IS NOT 'not an order'"
            " AND received_at BETWEEN ? AND ? ORDER BY id",
            (message["id"], utc_text(at - slack), utc_text(at + slack))).fetchall():
        theirs = customer_of(con, other)
        same = mine == theirs if mine and theirs else message["phone"] == other["phone"]
        if same and is_near(at, datetime.fromisoformat(other["received_at"])):
            found.append(other)
    return found


def states(others: list[sqlite3.Row]) -> tuple[str, ...]:
    approved = [other["status"] == "approved" for other in others]
    return ("open",) * (not all(approved)) + ("approved",) * any(approved)


def warn_others(con, message, before: set[int] = frozenset()) -> None:
    """After a message was handled: every open draft near it asks again, also when the clerk confirmed an earlier one.

    before: ids that were near this message until now. A draft that has no neighbour any more loses its note.
    """
    now = {other["id"] for other in neighbours(con, message)}
    for other in con.execute("SELECT m.*, d.id AS draft_id FROM messages m JOIN drafts d ON d.message_id = m.id WHERE m.status = 'ready'"
                             f" AND m.id IN ({','.join('?' * len(now | before))})", tuple(now | before)).fetchall():
        if other["id"] in now:
            if not con.execute("UPDATE draft_notes SET confirmed = 0 WHERE draft_id = ? AND text = ?",
                               (other["draft_id"], TEXTS["open"])).rowcount:
                con.execute("INSERT INTO draft_notes (draft_id, text, must_confirm) VALUES (?, ?, 1)", (other["draft_id"], TEXTS["open"]))
        elif "open" not in states(neighbours(con, other)):
            con.execute("DELETE FROM draft_notes WHERE draft_id = ? AND text = ?", (other["draft_id"], TEXTS["open"]))
        con.execute("UPDATE drafts SET version = version + 1 WHERE id = ?", (other["draft_id"],))

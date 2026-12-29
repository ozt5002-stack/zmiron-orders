"""The counts of one day, for Yael: does the draft save work, and where does it not? (T-17)"""
import json
from datetime import date, datetime, time, timedelta, timezone

from app.llm import ISRAEL, utc_text


def corrected(con, draft_id: int) -> bool:
    """Did the clerk approve something else than what the system prepared? Confirming is not a correction; filling in what was missing is."""
    log = [(r["action"], json.loads(r["before"] or "{}"), json.loads(r["after"] or "{}")) for r in con.execute(
        "SELECT action, before, after FROM audit_log WHERE draft_id = ? ORDER BY id", (draft_id,))]
    choices = [at for at, (action, *_) in enumerate(log) if action == "choose customer"]
    if choices:
        shown = log[choices[0]][1].get("customer")  # None: the phone is unknown, so nothing was corrected
        final = con.execute("SELECT customer_id FROM drafts WHERE id = ?", (draft_id,)).fetchone()["customer_id"]
        if shown is not None and shown != final:
            return True
        log = log[choices[-1] + 1:]  # choosing builds the draft again, and earlier changes are gone
    return any(action in ("add line", "remove line")
               or action == "change line" and any(before.get(key) != after.get(key) for key in ("sku", "quantity"))
               for action, before, after in log)


def day_counts(con, day: date) -> dict[str, int]:
    """Messages by the day they came in, Israel time. The groups are apart, and together they are all that came in."""
    start, end = (utc_text(datetime.combine(d, time(), ISRAEL).astimezone(timezone.utc)) for d in (day, day + timedelta(days=1)))
    rows = con.execute("SELECT m.status, d.id AS draft_id, k.kind FROM messages m LEFT JOIN drafts d ON d.message_id = m.id"
                       " LEFT JOIN closed_messages k ON k.message_id = m.id AND k.reopened = 0"
                       " WHERE m.received_at >= ? AND m.received_at < ?", (start, end)).fetchall()
    approved = [row["draft_id"] for row in rows if row["status"] == "approved"]
    changed = sum(corrected(con, draft_id) for draft_id in approved)
    typed = [row["status"] for row in rows if row["kind"] == "typed"]  # by hand although there was a draft, or because there was none
    handled = sum(row["kind"] == "handled" for row in rows)
    manual = sum(row["status"] == "manual" and row["kind"] is None for row in rows)
    return {"received": len(rows), "approved_unchanged": len(approved) - changed, "approved_corrected": changed,
            "typed_with_draft": typed.count("ready"), "typed_without_draft": typed.count("manual"), "handled": handled,
            "manual": manual, "waiting": len(rows) - len(approved) - len(typed) - handled - manual}

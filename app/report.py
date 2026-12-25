"""The counts of one day, for Yael: does the draft save work, and where does it not? (T-17)"""
from datetime import date, datetime, time, timedelta, timezone

from app.llm import ISRAEL, utc_text

CHANGES = ("change line", "add line", "remove line")  # answering a question of the draft is not a correction


def day_counts(con, day: date) -> dict[str, int]:
    """Messages by the day they came in, Israel time. The groups are apart, and together they are all that came in."""
    start, end = (utc_text(datetime.combine(d, time(), ISRAEL).astimezone(timezone.utc)) for d in (day, day + timedelta(days=1)))
    rows = con.execute(
        "SELECT m.status, EXISTS (SELECT 1 FROM audit_log a JOIN drafts d ON d.id = a.draft_id WHERE d.message_id = m.id AND ("
        f" a.action IN ({', '.join('?' * len(CHANGES))})"
        # The phone said who it is, and the clerk said otherwise. Choosing when the phone is unknown corrects nothing.
        " OR a.action = 'choose customer' AND json_extract(a.before, '$.customer') IS NOT NULL)) AS corrected"
        " FROM messages m WHERE m.received_at >= ? AND m.received_at < ?", (*CHANGES, start, end)).fetchall()
    approved = [row for row in rows if row["status"] == "approved"]
    manual = sum(row["status"] == "manual" for row in rows)
    corrected = sum(row["corrected"] for row in approved)
    return {"received": len(rows), "approved_unchanged": len(approved) - corrected, "approved_corrected": corrected,
            "manual": manual, "waiting": len(rows) - len(approved) - manual}

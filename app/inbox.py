"""The door for new messages. In production WhatsApp calls this; in the prototype, the form and the sample data."""
from datetime import datetime
from pathlib import Path

from app.db import connect
from app.llm import utc_text


def add_message(db_path: Path, external_id: str, phone: str, received_at: datetime, text: str | None = None,
                audio_path: str | None = None) -> tuple[int, bool]:
    """Returns (message id, is it new). The same WhatsApp id twice is one message (R-10)."""
    if (text is None) == (audio_path is None):
        raise ValueError("a message is either text or a recording")
    if text is not None:
        text = text.encode("utf-8", "replace").decode("utf-8")  # half an emoji cannot be stored, and must not lose the message
    with connect(db_path, write=True) as con:
        new = con.execute(
            "INSERT INTO messages (external_id, phone, kind, text, audio_path, received_at) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (external_id) DO NOTHING",
            (external_id, phone, "text" if audio_path is None else "audio", text, audio_path, utc_text(received_at))).rowcount
        row = con.execute("SELECT id FROM messages WHERE external_id = ?", (external_id,)).fetchone()
    return row["id"], new == 1

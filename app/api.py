"""What the clerk's screen reads and sends. Every route here needs a session (app/auth.py)."""
import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app import closing, corrections, export
from app.config import Settings
from app.db import connect
from app.inbox import add_message
from app.llm import utc_text
from app.near import customer_of, neighbours
from app.report import day_counts
from app.rules import typed_before
from app.seed import DEMO_DATE
from app.transcriber import MAX_BYTES, MIME, audio_type
from app.units import UNITS
from app.worker import MANUAL_TEXT

ISRAEL = ZoneInfo("Asia/Jerusalem")
MESSAGES_PER_HOUR = 60
CHOICES_PER_HOUR = 60  # choosing a customer can ask the model again
MAX_TEXT = 2000
NEW_MESSAGE = "new message"  # action in the audit log; also what the hourly limit counts

STATUS_TEXT = {"queued": "ממתינה", "transcribing": "בתמלול", "processing": "בעיבוד", "ready": "לבדיקה",
               "manual": "לטיפול ידני", "approved": "אושרה"}
CLOSED_TEXT = {"typed": "הוקלדה ידנית", "handled": "טופלה"}  # R-21


class NewMessage(BaseModel):
    phone: str = Field(pattern=r"^\+?[0-9][0-9 -]{7,18}$")
    text: str = Field(min_length=1, max_length=MAX_TEXT, pattern=r"\S")


PHONE = NewMessage.model_fields["phone"].metadata[0].pattern


class Change(BaseModel):
    version: int  # the version of the draft that the clerk sees


class LineChange(Change):
    sku: str | None = Field(default=None, max_length=20)
    quantity: float | None = Field(default=None, gt=0, le=100_000, allow_inf_nan=False)


class NewLine(Change):
    sku: str = Field(max_length=20)
    quantity: float = Field(gt=0, le=100_000, allow_inf_nan=False)


class MessageChange(BaseModel):
    version: int | None  # None: she sees a message without a draft


class PutBack(MessageChange):
    closings: int  # how many times it had been closed or put back when she saw it


class Closing(PutBack):
    kind: Literal["typed", "handled"]


class CustomerChoice(MessageChange):
    customer_id: int


def demo_time(now: datetime) -> datetime:
    """The sample data ends on one day, so a new message gets that day and the time of now."""
    return datetime.combine(DEMO_DATE, now.astimezone(ISRAEL).time(), ISRAEL).astimezone(timezone.utc)


def plain_phone(phone: str) -> str:
    """050-1234567, +972 50 123 4567 and 00972501234567 are the same phone."""
    digits = phone.replace(" ", "").replace("-", "")
    if digits.startswith("00972"):
        digits = digits[2:]
    return "+972" + digits[1:] if digits.startswith("0") else "+" + digits.lstrip("+")


def message_rows(con, where: str, *values) -> list[dict]:
    rows = con.execute(
        "SELECT m.id, m.audio_path, m.chosen_customer_id, m.reader_json IS NOT NULL AS was_read, m.external_id, m.phone, m.kind, coalesce(m.text, m.transcript, '') AS text, m.received_at, m.status, m.reason,"
        " d.id AS draft_id, d.version, c.name AS customer, c.branch, k.kind AS closed_kind, k.clerk AS closed_by, k.at AS closed_at,"
        " coalesce((SELECT changes FROM closed_messages WHERE message_id = m.id), 0) AS closings,"
        " (SELECT clerk FROM closed_messages WHERE message_id = m.id AND kind = 'typed' AND reopened = 1) AS typed_before,"
        " (SELECT count(*) FROM draft_lines l WHERE l.draft_id = d.id) AS lines,"
        " (SELECT count(*) FROM draft_lines l WHERE l.draft_id = d.id AND l.colour = 'red') AS red,"
        " (SELECT count(*) FROM draft_lines l WHERE l.draft_id = d.id AND l.colour = 'yellow' AND l.confirmed = 0)"
        " + (SELECT count(*) FROM draft_notes n WHERE n.draft_id = d.id AND n.must_confirm = 1 AND n.confirmed = 0) AS yellow"
        " FROM messages m LEFT JOIN drafts d ON d.message_id = m.id LEFT JOIN customers c ON c.id = d.customer_id"
        " LEFT JOIN closed_messages k ON k.message_id = m.id AND k.reopened = 0"
        f" WHERE {where} ORDER BY m.received_at, m.id", values)
    found = []
    for row in map(dict, rows):
        sample, path = row["external_id"].removeprefix("sample-"), row.pop("audio_path")
        if row["draft_id"] is None and (customer := customer_of(con, row)):  # no draft yet, or typed by hand: she still sees who it is
            row["customer"], row["branch"] = con.execute("SELECT name, branch FROM customers WHERE id = ?", (customer,)).fetchone()
        before = row.pop("typed_before")  # without a draft there is no note to confirm, but she still has to know
        row["typed_note"] = typed_before(before).text if before and row["draft_id"] is None else None
        found.append({**row, "has_audio": path is not None, "status_text": CLOSED_TEXT.get(row["closed_kind"], STATUS_TEXT[row["status"]]),
                      "reason_text": MANUAL_TEXT.get(row["reason"]), "sample": sample if sample != row["external_id"] else None})
    return found


def product_info(con, skus: set[str]) -> dict[str, dict]:
    marks = ",".join("?" * len(skus))
    return {r["sku"]: dict(r) for r in con.execute(
        f"SELECT sku, name, unit, price, active FROM products WHERE sku IN ({marks})", tuple(skus))}


def draft_of(con, draft_id: int) -> dict:
    draft = dict(con.execute("SELECT id, version, status, customer_id FROM drafts WHERE id = ?", (draft_id,)).fetchone())
    lines = [dict(r) for r in con.execute("SELECT * FROM draft_lines WHERE draft_id = ? ORDER BY id", (draft_id,))]
    for line in lines:
        line["candidates"] = json.loads(line["candidates"])
    products = product_info(con, {s for line in lines for s in (line["sku"], *line["candidates"]) if s})
    for line in lines:
        line["product"] = products.get(line["sku"])
        line["candidates"] = [products[s] for s in line["candidates"]]
        line["said_unit"] = {None: None, "other": "יחידה אחרת"}.get(line["said_unit"], UNITS.get(line["said_unit"], ("",))[0])
    draft["lines"] = lines
    sent = con.execute("SELECT clerk, approved_at, status, file FROM exports WHERE draft_id = ?", (draft_id,)).fetchone()
    draft["export"] = dict(sent) if sent else None
    draft["why_not"] = export.why_not(con, draft)
    draft["notes"] = [dict(r) for r in con.execute(
        "SELECT id, text, must_confirm, confirmed FROM draft_notes WHERE draft_id = ? ORDER BY must_confirm DESC, id", (draft_id,))]
    draft["customer"] = dict(con.execute(
        "SELECT id, name, branch, priority_code, agent FROM customers WHERE id = ?", (draft["customer_id"],)).fetchone()
    ) if draft["customer_id"] else None
    return draft


def done_this_hour(con, clerk: str, action: str, now: datetime) -> int:
    return con.execute("SELECT count(*) FROM audit_log WHERE clerk = ? AND action = ? AND at > ?",
                       (clerk, action, utc_text(now - timedelta(hours=1)))).fetchone()[0]


def add_api(app: FastAPI, settings: Settings) -> None:
    db = settings.db_path

    @app.exception_handler(corrections.Refused)
    async def refused(_, error: corrections.Refused):
        return JSONResponse({"error": str(error)}, status_code=error.status)

    @app.get("/api/choices")
    def choices():
        """What a clerk can choose from: active products and all customers."""
        with connect(db) as con:
            return {"products": [dict(r) for r in con.execute("SELECT sku, name, unit FROM products WHERE active = 1 ORDER BY name, sku")],
                    "customers": [dict(r) for r in con.execute("SELECT id, name, branch, priority_code FROM customers ORDER BY name, branch")]}

    @app.post("/api/messages/{message_id}/customer")
    def choose_customer(message_id: int, form: CustomerChoice, request: Request):
        now = datetime.now(timezone.utc)
        with connect(db) as con:
            if done_this_hour(con, request.state.clerk, "choose customer", now) >= CHOICES_PER_HOUR:
                raise HTTPException(429, "אפשר לבחור לקוח עד 60 פעמים בשעה")
        corrections.choose_customer(db, request.state.clerk, message_id, form.version, form.customer_id)
        app.state.worker.wake()
        return {}

    @app.post("/api/messages/{message_id}/close")
    def close_message(message_id: int, form: Closing, request: Request):
        closing.close(db, request.state.clerk, message_id, form.version, form.closings, form.kind)
        return {}

    @app.post("/api/messages/{message_id}/reopen")
    def reopen_message(message_id: int, form: PutBack, request: Request):
        closing.reopen(db, request.state.clerk, message_id, form.version, form.closings)
        return {}

    @app.post("/api/drafts/{draft_id}/lines")
    def add_line(draft_id: int, form: NewLine, request: Request):
        corrections.add_line(db, request.state.clerk, draft_id, form.version, form.sku, form.quantity)
        return {}

    @app.post("/api/drafts/{draft_id}/lines/{line_id}")
    def change_line(draft_id: int, line_id: int, form: LineChange, request: Request):
        return {"ask_to_remember": corrections.change_line(db, request.state.clerk, draft_id, form.version, line_id, form.sku, form.quantity)}

    @app.post("/api/drafts/{draft_id}/lines/{line_id}/remember")
    def remember(draft_id: int, line_id: int, form: Change, request: Request):
        corrections.remember(db, request.state.clerk, draft_id, form.version, line_id)
        return {}

    @app.post("/api/drafts/{draft_id}/lines/{line_id}/remove")
    def remove_line(draft_id: int, line_id: int, form: Change, request: Request):
        corrections.remove_line(db, request.state.clerk, draft_id, form.version, line_id)
        return {}

    @app.post("/api/drafts/{draft_id}/lines/{line_id}/confirm")
    def confirm_line(draft_id: int, line_id: int, form: Change, request: Request):
        corrections.confirm_line(db, request.state.clerk, draft_id, form.version, line_id)
        return {}

    @app.post("/api/drafts/{draft_id}/approve")
    def approve(draft_id: int, form: Change, request: Request):
        return {"exported": export.approve(db, settings.export_path, request.state.clerk, draft_id, form.version)}

    @app.post("/api/drafts/{draft_id}/notes/{note_id}/confirm")
    def confirm_note(draft_id: int, note_id: int, form: Change, request: Request):
        corrections.confirm_note(db, request.state.clerk, draft_id, form.version, note_id)
        return {}

    @app.get("/api/messages")
    def list_messages(done: bool = False):
        with connect(settings.db_path) as con:
            return {"messages": message_rows(con, f"{'' if done else 'NOT '}(m.status = 'approved' OR k.message_id IS NOT NULL)"),
                    "demo_date": DEMO_DATE.isoformat()}

    @app.get("/api/day")
    def day(date: date = DEMO_DATE):
        with connect(settings.db_path) as con:
            return {"date": date.isoformat(), **day_counts(con, date)}

    @app.get("/api/messages/{message_id}")
    def one_message(message_id: int):
        with connect(settings.db_path) as con:
            found = message_rows(con, "m.id = ?", message_id)
            if not found:
                raise HTTPException(404, "ההודעה לא נמצאה")
            message = found[0]
            message["draft"] = draft_of(con, message["draft_id"]) if message["draft_id"] else None
            message["can_choose_customer"] = bool(message["was_read"]) and message["reason"] != "not an order" and message["closed_kind"] is None
            near = [other["id"] for other in neighbours(con, message, waiting=True)]  # R-10: she can open them from here
            message["nearby"] = message_rows(con, f"m.id IN ({', '.join('?' * len(near))})", *near)
            message["same_phone"] = [dict(r) for r in con.execute(
                "SELECT c.id, c.name, c.branch FROM customers c JOIN customer_phones p ON p.customer_id = c.id"
                " WHERE p.phone = ? ORDER BY c.id", (message["phone"],))]
        return message

    @app.post("/api/messages")
    def new_message(form: NewMessage, request: Request):
        external_id = f"form-{uuid.uuid4()}"
        now = count_message(request.state.clerk, external_id)
        message_id, _ = add_message(settings.db_path, external_id, plain_phone(form.phone), demo_time(now), text=form.text)
        app.state.worker.wake()
        return {"id": message_id}

    def count_message(clerk: str, external_id: str) -> datetime:
        """The hourly limit of one clerk, for texts and recordings together."""
        now = datetime.now(timezone.utc)
        with connect(settings.db_path, write=True) as con:
            if done_this_hour(con, clerk, NEW_MESSAGE, now) >= MESSAGES_PER_HOUR:
                raise HTTPException(429, "אפשר להכניס עד 60 הודעות בשעה")
            con.execute("INSERT INTO audit_log (at, clerk, action, after) VALUES (?, ?, ?, ?)",
                        (utc_text(now), clerk, NEW_MESSAGE, json.dumps({"message": external_id})))
        return now

    @app.post("/api/recordings")
    async def new_recording(request: Request):
        """The body is the file, the phone is in a header: an address with a phone in it would end up in logs."""
        phone, data = request.headers.get("x-phone", ""), bytearray()
        if not re.fullmatch(PHONE, phone):
            raise HTTPException(422, "הטלפון לא תקין")
        async for part in request.stream():
            data += part
            if len(data) > MAX_BYTES:
                raise HTTPException(413, "ההקלטה גדולה מדי, עד 10 מ\"ב")
        kind = audio_type(bytes(data[:16]))
        if kind is None:
            raise HTTPException(415, "סוג הקובץ לא נתמך. אפשר ogg, mp3, m4a או wav")
        return {"id": await run_in_threadpool(store_recording, request.state.clerk, phone, bytes(data), kind)}

    def store_recording(clerk: str, phone: str, data: bytes, kind: str) -> int:
        name = f"{uuid.uuid4()}.{kind}"
        now = count_message(clerk, f"form-{name}")
        settings.upload_path.mkdir(parents=True, exist_ok=True)
        (settings.upload_path / name).write_bytes(data)
        message_id, _ = add_message(settings.db_path, f"form-{name}", plain_phone(phone), demo_time(now), audio_path=name)
        app.state.listener.wake()
        return message_id

    @app.get("/api/messages/{message_id}/audio")
    def audio(message_id: int):
        with connect(db) as con:
            row = con.execute("SELECT audio_path FROM messages WHERE id = ?", (message_id,)).fetchone()
        path = settings.upload_path / row["audio_path"] if row and row["audio_path"] else None
        if path is None or not path.is_file():
            raise HTTPException(404, "ההקלטה לא נמצאה")
        return FileResponse(path, media_type=MIME[path.suffix[1:]])

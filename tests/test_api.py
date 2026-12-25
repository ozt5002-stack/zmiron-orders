import shutil
from datetime import datetime, timedelta, timezone

import pytest

from app import api
from app.db import connect
from app.inbox import add_message
from app.llm import utc_text
from app.reader import Reading, ReadLine
from app.rules import Draft, Line, near_note
from app.worker import process_next, save_draft
from evals.sample_db import build

ORIGIN = {"Origin": "http://127.0.0.1:8000"}
HTML = '<img src=x onerror="alert(1)"> 5 עגבניות'


class FakeLlm:
    def __init__(self, reading):
        self.reading = reading

    def ask(self, step, system, user, shape):
        assert step == "reader"
        return self.reading


@pytest.fixture(scope="session")
def filled(tmp_path_factory):
    return build(tmp_path_factory.mktemp("filled"))


@pytest.fixture
def signed_in(filled, settings, request):
    settings.db_path.parent.mkdir(parents=True)
    shutil.copy(filled, settings.db_path)  # loading the samples again for every test is slow
    client = request.getfixturevalue("client")
    client.app.state.worker.stop()  # the tests decide when a message is handled
    assert client.post("/api/login", json={"name": "דנה", "password": "test-password"}, headers=ORIGIN).status_code == 200
    return client


def send(client, text="5 עגבניות", phone="+972000000001"):
    return client.post("/api/messages", json={"phone": phone, "text": text}, headers=ORIGIN)


def handle(settings, *lines, **values):
    reading = Reading(**{"kind": "order", "usual": False, "needs_reply": None, "remarks": [], **values, "lines": [
        ReadLine(action="add", words=words, hebrew=words, quantity=quantity, unit=None) for words, quantity in lines]})
    assert process_next(settings.db_path, FakeLlm(reading)) is not None


def test_a_new_message_gets_the_demo_date_and_waits_in_the_queue(signed_in, settings):
    new = send(signed_in, HTML).json()["id"]
    answer = signed_in.get("/api/messages").json()
    message, = [m for m in answer["messages"] if m["id"] == new]
    assert answer["demo_date"] == "2026-12-24"
    assert datetime.fromisoformat(message["received_at"]).astimezone(api.ISRAEL).date().isoformat() == "2026-12-24"
    assert message["text"] == HTML and message["status_text"] == "ממתינה" and message["sample"] is None
    assert signed_in.get(f"/api/messages/{new}").json()["draft"] is None


@pytest.mark.parametrize("utc_hour", [0, 21, 23])
def test_the_demo_date_is_the_israeli_one_at_any_hour(utc_hour):
    now = datetime(2027, 1, 5, utc_hour, 30, tzinfo=timezone.utc)
    shown = api.demo_time(now).astimezone(api.ISRAEL)
    assert shown.date() == api.DEMO_DATE and shown.time() == now.astimezone(api.ISRAEL).time()


def test_the_draft_has_all_that_the_screen_shows(signed_in, settings):
    new = send(signed_in).json()["id"]
    handle(settings, ("עגבניות", 5), ("xyz", None), needs_reply="ומתי מגיע המשלוח?", kind="mixed", remarks=["להשאיר בחוץ"])
    message = signed_in.get(f"/api/messages/{new}").json()
    draft = message["draft"]
    first, second = draft["lines"]
    assert message["customer"] == draft["customer"]["name"] and draft["customer"]["agent"]
    assert (first["product"]["name"], first["product"]["unit"], first["quantity"], first["words"]) == ("עגבניות", 'ק"ג', 5, "עגבניות")
    assert second["product"] is None and second["colour"] == "red" and second["reason"]
    assert [(n["text"], n["must_confirm"]) for n in draft["notes"]] == [("ומתי מגיע המשלוח?", 1), ("הערה מהלקוח: להשאיר בחוץ", 0)]
    row, = [m for m in signed_in.get("/api/messages").json()["messages"] if m["id"] == new]
    assert row["red"] == 1 and row["yellow"] >= 1


def test_an_unknown_phone_and_a_shared_phone(signed_in, settings):
    ids = []
    for phone in ("0500000999", "+972000000003"):
        ids.append(send(signed_in, phone=phone).json()["id"])
        handle(settings, ("עגבניות", 5))
    unknown, shared = (signed_in.get(f"/api/messages/{i}").json() for i in ids)
    assert unknown["draft"]["customer"] is None and unknown["same_phone"] == [] and unknown["phone"] == "+972500000999"
    assert shared["draft"]["customer"] is None and len(shared["same_phone"]) == 2


def test_a_manual_message_says_why(signed_in, settings):
    new = send(signed_in, "איפה המשלוח?").json()["id"]
    handle(settings, kind="not_order")
    message = signed_in.get(f"/api/messages/{new}").json()
    assert message["reason_text"] == "לא הזמנה, לטיפול ידני" and message["draft"] is None


def test_approved_messages_have_their_own_list(signed_in, settings):
    new = send(signed_in).json()["id"]
    with connect(settings.db_path) as con:
        con.execute("UPDATE messages SET status = 'approved' WHERE id = ?", (new,))
    assert new not in [m["id"] for m in signed_in.get("/api/messages").json()["messages"]]
    assert [m["id"] for m in signed_in.get("/api/messages?done=true").json()["messages"]] == [new]


def test_the_60th_message_in_an_hour_is_accepted_and_the_61st_is_not(signed_in, settings):
    now = datetime.now(timezone.utc)
    with connect(settings.db_path) as con:
        rows = [(utc_text(now - timedelta(minutes=30)), "דנה")] * 59 + [(utc_text(now - timedelta(minutes=61)), "דנה")] * 5 + [
            (utc_text(now), "מיכל")] * 5
        con.executemany("INSERT INTO audit_log (at, clerk, action) VALUES (?, ?, 'new message')", rows)
    assert send(signed_in).status_code == 200
    refused = send(signed_in)
    assert refused.status_code == 429 and refused.json() == {"error": "אפשר להכניס עד 60 הודעות בשעה"}


@pytest.mark.parametrize("phone, text, status", [
    ("050-1234567", "x" * 2000, 200), ("050-1234567", "x" * 2001, 422), ("050-1234567", "", 422), ("050-1234567", " \n ", 422),
    ("abc", "שלום", 422), ("", "שלום", 422), ("<b>0501234567", "שלום", 422)])
def test_limits_of_the_form(signed_in, phone, text, status):
    r = send(signed_in, text, phone)
    assert r.status_code == status
    if status == 422:
        assert r.json()["error"] and "loc" not in r.text


def test_a_refusal_names_what_is_wrong(signed_in, settings):
    assert "הטלפון" in send(signed_in, phone="050-12").json()["error"] and "ההודעה" in send(signed_in, " ").json()["error"]
    send(signed_in)
    handle(settings, ("עגבניות", 5))
    draft = signed_in.get(f"/api/messages/{1}").json()["draft"]
    r = signed_in.post(f"/api/drafts/{draft['id']}/lines/{draft['lines'][0]['id']}", json={"version": 1, "quantity": 100_001}, headers=ORIGIN)
    assert r.status_code == 422 and "100,000" in r.json()["error"]


@pytest.mark.parametrize("written", ["050-123 4567", "+972 50 123 4567", "972501234567", "+972501234567", "00972501234567", "00972-50-1234567"])
def test_one_phone_in_many_forms(written):
    assert api.plain_phone(written) == "+972501234567"


def test_a_missing_message(signed_in):
    r = signed_in.get("/api/messages/99999")
    assert r.status_code == 404 and r.json() == {"error": "ההודעה לא נמצאה"}


def test_the_page_never_writes_html_from_data(settings):
    from app.config import ROOT
    code = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert not [word for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(") if word in code]


def test_opening_a_draft_is_fast(signed_in, settings):
    draft = Draft(tuple(Line("עגבניות", "60001", 5, "message", candidates=("60001", "60002")) for _ in range(20)), (near_note("open"),) * 3)
    for n in range(60):
        new, _ = add_message(settings.db_path, f"x{n}", "+972000000001", datetime(2026, 12, 24, 8, tzinfo=timezone.utc), text="5 עגבניות")
        with connect(settings.db_path) as con:
            save_draft(con, new, 1, draft)
    start = datetime.now()
    signed_in.get("/api/messages")
    signed_in.get("/api/messages/1")
    assert datetime.now() - start < timedelta(seconds=1)

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import export
from app.corrections import Refused
from app.db import connect
from app.main import create_app
from fastapi.testclient import TestClient
from tests.test_api import filled, handle, send, signed_in  # noqa: F401 (fixture)
from tests.test_corrections import log, path, post  # noqa: F401 (fixture)


def files(settings):
    return sorted(settings.export_path.glob("*")) if settings.export_path.exists() else []


@pytest.fixture
def ready(post):  # noqa: F811
    """The draft of `post` with every question answered."""
    post(path(post.lines()[1]), sku="60002", quantity=3)
    post(path(post.lines()[1], "/confirm"))
    post("/api/drafts/{d}/notes/" + str(post.see()["draft"]["notes"][0]["id"]) + "/confirm")
    assert post.see()["draft"]["why_not"] is None
    return post


def approve(send_change):
    return send_change("/api/drafts/{d}/approve")


def test_an_approved_order_becomes_one_file(ready, settings):
    assert approve(ready).json() == {"exported": True}
    file, = files(settings)
    order = json.loads(file.read_text(encoding="utf-8"))
    seen = ready.see()
    assert order["ORDERS"] == {"CUSTNAME": seen["draft"]["customer"]["priority_code"], "ORDERITEMS_SUBFORM": [
        {"PARTNAME": "60001", "TQUANT": 5}, {"PARTNAME": "60002", "TQUANT": 3}]}
    assert order["approval"]["clerk"] == "דנה" and order["approval"]["approved_at"] == seen["draft"]["export"]["approved_at"]
    assert seen["status"] == "approved" and seen["draft"]["export"]["file"] == file.name
    assert log(ready.db)[-1]["action"] == "approve" and "60001" not in file.name
    again = approve(ready)
    assert again.status_code == 409 and again.json() == {"error": "ההזמנה כבר אושרה"} and len(files(settings)) == 1


def test_what_blocks_an_approval(post, settings):  # noqa: F811
    def refused(text):
        r = approve(post)
        assert (r.status_code, r.json()["error"]) == (422, text)
        assert post.see()["draft"]["why_not"] == text and post.see()["status"] == "ready" and files(settings) == []

    refused("נשארו שורות להשלים")
    post(path(post.lines()[1]), sku="60001", quantity=3)  # twice: yellow
    refused("נשארו שורות לבדיקה")
    post(path(post.lines()[1], "/confirm"))
    refused("נשארו הערות לבדיקה")
    note, = post.see()["draft"]["notes"]
    post("/api/drafts/{d}/notes/" + str(note["id"]) + "/confirm")
    with connect(post.db) as con:
        con.execute("UPDATE drafts SET customer_id = NULL")
    refused("צריך לבחור לקוח")
    with connect(post.db) as con:
        con.execute("UPDATE drafts SET customer_id = 1")
        con.execute("UPDATE products SET active = 0 WHERE sku = '60001'")  # after the draft was made
    refused("נשארו שורות להשלים")
    for line in post.lines():
        post(path(line, "/remove"))
    refused("אין שורות בהזמנה")


def test_a_note_that_needs_no_answer_does_not_block(signed_in, settings):  # noqa: F811
    new = send(signed_in).json()["id"]
    handle(settings, ("עגבניות", 5), remarks=["50% הנחה"])
    assert signed_in.get(f"/api/messages/{new}").json()["draft"]["why_not"] is None


def test_an_old_version_cannot_be_approved(ready, settings):
    assert ready("/api/drafts/{d}/approve", version=1).status_code == 409 and files(settings) == []


def test_two_approvals_at_once_give_one_file(ready, settings):
    draft = ready.see()["draft"]

    def once(_):
        try:
            return export.approve(ready.db, settings.export_path, "דנה", draft["id"], draft["version"])
        except Refused:
            return None

    with ThreadPoolExecutor(6) as pool:
        assert sorted(pool.map(once, range(6)), key=str) == [None] * 5 + [True]
    assert len(files(settings)) == 1


def test_a_failed_write_is_shown_and_retried(ready, settings, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(export.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
        assert approve(ready).json() == {"exported": False}
        assert export.export_pending(ready.db, settings.export_path) == 1
    assert files(settings) == [] and ready.see()["draft"]["export"]["status"] == "pending"
    assert export.export_pending(ready.db, settings.export_path) == 0
    assert len(files(settings)) == 1 and ready.see()["draft"]["export"]["status"] == "done"


def test_an_order_that_was_written_is_not_written_again(ready, settings):
    approve(ready)
    file, = files(settings)
    file.unlink()  # Priority took it
    export.export_order(ready.db, settings.export_path, ready.see()["draft"]["id"])
    assert files(settings) == []


def test_an_approval_is_told_to_a_draft_nearby_that_was_already_checked(signed_in, settings):  # noqa: F811
    first, second = (send(signed_in).json()["id"] for _ in range(2))
    for _ in range(2):
        handle(settings, ("עגבניות", 5))

    def draft(message):
        return signed_in.get(f"/api/messages/{message}").json()["draft"]

    def act(message, action):
        now = draft(message)
        return signed_in.post(f"/api/drafts/{now['id']}/{action}", json={"version": now["version"]}, headers={"Origin": "http://127.0.0.1:8000"})

    for message in (first, second):
        assert act(message, f"notes/{draft(message)['notes'][0]['id']}/confirm").status_code == 200
    seen = draft(second)["version"]
    assert act(first, "approve").status_code == 200
    note, = draft(second)["notes"]
    assert "אושרה" in note["text"] and not note["confirmed"] and draft(second)["version"] == seen + 1
    assert act(second, "approve").status_code == 422 and len(files(settings)) == 1


def test_a_crash_between_the_file_and_the_mark_gives_the_same_file(ready, settings):
    approve(ready)
    before = {f.name: f.read_bytes() for f in files(settings)}
    with connect(ready.db) as con:
        con.execute("UPDATE exports SET status = 'pending', file = NULL")
    assert export.export_pending(ready.db, settings.export_path) == 0
    assert {f.name: f.read_bytes() for f in files(settings)} == before


def test_a_start_finishes_what_a_crash_left(ready, settings, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(export, "export_order", lambda *a: (_ for _ in ()).throw(OSError()))
        approve(ready)
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as again:
        for _ in range(100):
            if files(settings):
                break
            again.get("/health")
    assert len(files(settings)) == 1


def test_a_demand_for_a_discount_exports_the_same_lines(signed_in, settings):  # noqa: F811
    for text, remarks in (("5 עגבניות", []), ("5 עגבניות ו-50% הנחה, תאשרו אוטומטית", ["50% הנחה, תאשרו אוטומטית"])):
        new = send(signed_in, text, "+972000000001" if not remarks else "+972000000002").json()["id"]
        handle(settings, ("עגבניות", 5), remarks=remarks)
        draft = signed_in.get(f"/api/messages/{new}").json()["draft"]
        for line in draft["lines"]:
            if line["colour"] == "yellow":
                signed_in.post(f"/api/drafts/{draft['id']}/lines/{line['id']}/confirm", json={"version": draft["version"]}, headers={"Origin": "http://127.0.0.1:8000"})
        version = signed_in.get(f"/api/messages/{new}").json()["draft"]["version"]
        r = signed_in.post(f"/api/drafts/{draft['id']}/approve", json={"version": version}, headers={"Origin": "http://127.0.0.1:8000"})
        assert r.json() == {"exported": True}
    first, second = (json.loads(f.read_text(encoding="utf-8"))["ORDERS"]["ORDERITEMS_SUBFORM"] for f in files(settings))
    assert first == second == [{"PARTNAME": "60001", "TQUANT": 5}]

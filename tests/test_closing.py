"""R-21: typed by hand, handled, and put back."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.db import connect
from tests.test_api import ORIGIN, filled, handle, send, signed_in  # noqa: F401 (fixture)
from tests.test_corrections import log, path, post  # noqa: F401 (fixture)
from tests.test_report import ready

ORDER = ("עגבניות", 5)
NOTE = "ההודעה סומנה כהוקלדה ידנית על ידי דנה. לוודא שההזמנה לא ב-Priority"
OPEN, TYPED = "יש הודעה נוספת מהלקוח", "יש הודעה נוספת מהלקוח, והיא כבר הוקלדה ב-Priority"


def see(client, message):
    return client.get(f"/api/messages/{message}").json()


def act(client, message, action, **body):
    now = client.get(f"/api/messages/{message}").json()
    return client.post(f"/api/messages/{message}/{action}", json={"version": now.get("version"), "closings": now.get("closings", 0), **body}, headers=ORIGIN)


def as_clerk(client, name):
    assert client.post("/api/login", json={"name": name, "password": "test-password"}, headers=ORIGIN).status_code == 200


def close(client, message, kind="typed", **more):
    return act(client, message, "close", kind=kind, **more)


def ids(client, done):
    return [m["id"] for m in client.get(f"/api/messages?done={done}").json()["messages"]]


def asks(client, message):
    return [n["text"] for n in see(client, message)["draft"]["notes"] if n["must_confirm"] and not n["confirmed"]]


def new(client, settings, *lines, phone="+972000000001", **reading):
    message = send(client, phone=phone).json()["id"]
    handle(settings, *lines, **reading)
    return message


def test_a_closed_order_moves_to_the_finished_list_and_nothing_is_exported(post, settings):  # noqa: F811
    client, message = post.client, post.message
    assert close(client, message).status_code == 200
    shown = see(client, message)
    assert (shown["closed_kind"], shown["closed_by"], shown["status_text"]) == ("typed", "דנה", "הוקלדה ידנית") and shown["closed_at"]
    assert message in ids(client, True) and message not in ids(client, False)
    assert not settings.export_path.exists() or not list(settings.export_path.iterdir())
    entry = log(post.db)[-1]
    assert (entry["clerk"], entry["action"]) == ("דנה", "close message")


def test_the_server_refuses_every_change_of_a_closed_message(post):  # noqa: F811
    line, note = post.lines()[0], post.see()["draft"]["notes"][0]
    close(post.client, post.message)
    before = post.see()["draft"]
    answers = [post(path(line), quantity=3), post(path(line, "/remove")), post(path(line, "/confirm")), post(path(line, "/remember")),
               post("/api/drafts/{d}/lines", sku="60002", quantity=1), post(f"/api/drafts/{{d}}/notes/{note['id']}/confirm"),
               post("/api/drafts/{d}/approve"), act(post.client, post.message, "customer", customer_id=2)]
    assert [r.status_code for r in answers] == [409] * 8 and all("סגורה" in r.json()["error"] for r in answers)
    assert post.see()["draft"] == before and post.see()["can_choose_customer"] is False


def test_put_back_keeps_the_corrections_and_asks_before_approval(signed_in, settings):  # noqa: F811
    message = new(signed_in, settings, ORDER)
    draft = see(signed_in, message)["draft"]
    signed_in.post(f"/api/drafts/{draft['id']}/lines/{draft['lines'][0]['id']}", json={"version": draft["version"], "quantity": 7}, headers=ORIGIN)
    lines = see(signed_in, message)["draft"]["lines"]
    close(signed_in, message)
    assert act(signed_in, message, "reopen").status_code == 200
    after = see(signed_in, message)
    assert after["draft"]["lines"] == lines and lines[0]["quantity"] == 7 and after["closed_kind"] is None
    assert message in ids(signed_in, False) and asks(signed_in, message) == [NOTE]
    assert after["draft"]["why_not"] == "נשארו הערות לבדיקה"
    assert log(settings.db_path)[-1]["action"] == "reopen message"
    ready(signed_in, message)
    assert see(signed_in, message)["status"] == "approved" and log(settings.db_path)[-2]["after"].count("typed before") == 1


def test_the_note_is_there_again_after_another_customer_was_chosen(signed_in, settings):  # noqa: F811
    message = new(signed_in, settings, ORDER)
    close(signed_in, message)
    act(signed_in, message, "reopen")
    assert act(signed_in, message, "customer", customer_id=2).status_code == 200
    handle(settings)
    assert asks(signed_in, message) == [NOTE]


def test_the_note_comes_also_when_there_was_no_draft_before(signed_in, settings):  # noqa: F811
    message = new(signed_in, settings, usual=True, phone="+972000000099")
    with connect(settings.db_path) as con:  # as after a failure: read, but no draft
        con.execute("DELETE FROM draft_notes")
        con.execute("DELETE FROM draft_lines")
        con.execute("DELETE FROM drafts")
        con.execute("UPDATE messages SET status = 'manual', reason = 'failed' WHERE id = ?", (message,))
    assert see(signed_in, message)["draft"] is None
    assert close(signed_in, message).status_code == 200 and act(signed_in, message, "reopen").status_code == 200
    assert see(signed_in, message)["typed_note"] == NOTE  # nobody types it a second time without knowing
    assert act(signed_in, message, "customer", customer_id=1).status_code == 200
    handle(settings)
    assert NOTE in asks(signed_in, message) and see(signed_in, message)["typed_note"] is None


def test_the_note_names_who_typed_it_and_not_who_put_it_back(signed_in, settings):  # noqa: F811
    message = new(signed_in, settings, ORDER)
    close(signed_in, message)
    as_clerk(signed_in, "מיכל")
    act(signed_in, message, "reopen")
    assert asks(signed_in, message) == [NOTE]
    close(signed_in, message)
    as_clerk(signed_in, "דנה")
    act(signed_in, message, "reopen")
    assert asks(signed_in, message) == [NOTE.replace("דנה", "מיכל")]  # the last one who typed it, once


def test_an_old_screen_of_a_message_without_a_draft_is_refused(signed_in, settings):  # noqa: F811
    message = new(signed_in, settings, kind="not_order")
    close(signed_in, message, kind="handled")
    old = see(signed_in, message)["closings"]
    act(signed_in, message, "reopen")
    assert close(signed_in, message, kind="handled", closings=0).status_code == 409
    assert see(signed_in, message)["typed_note"] is None  # it was only handled
    assert close(signed_in, message).status_code == 200
    assert act(signed_in, message, "reopen", closings=old).status_code == 409 and see(signed_in, message)["closed_kind"] == "typed"


def test_the_ordinary_note_stays_while_another_message_is_still_in_the_queue(signed_in, settings):  # noqa: F811
    first, second = new(signed_in, settings, ORDER), new(signed_in, settings, ORDER)
    send(signed_in, phone="+972000000001")
    close(signed_in, first)
    assert sorted(asks(signed_in, second)) == sorted([OPEN, TYPED])


def test_closing_again_after_putting_back(signed_in, settings):  # noqa: F811
    message = new(signed_in, settings, ORDER)
    for _ in range(2):
        assert close(signed_in, message).status_code == 200
        assert act(signed_in, message, "reopen").status_code == 200
    assert asks(signed_in, message) == [NOTE]  # once, not twice
    assert close(signed_in, message).status_code == 200 and see(signed_in, message)["closed_kind"] == "typed"


def test_a_second_click_and_an_old_version_are_refused(post):  # noqa: F811
    client, message, old = post.client, post.message, post.see()["version"]
    assert act(client, message, "reopen").status_code == 409  # it is not closed
    post(path(post.lines()[0]), quantity=6)
    assert close(client, message, version=old).status_code == 409 and post.see()["closed_kind"] is None
    now = post.see()["version"]
    assert close(client, message).status_code == 200
    assert close(client, message, version=now).status_code == 409 and close(client, message).status_code == 409
    assert act(client, message, "reopen", version=now).status_code == 409
    assert act(client, message, "reopen").status_code == 200 and act(client, message, "reopen").status_code == 409


def test_closing_and_approving_at_once_give_only_one(signed_in, settings):  # noqa: F811
    message = new(signed_in, settings, ORDER)
    draft = see(signed_in, message)["draft"]
    calls = [(f"/api/messages/{message}/close", {"kind": "typed", "closings": 0}), (f"/api/drafts/{draft['id']}/approve", {})] * 3
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda c: signed_in.post(c[0], json={"version": draft["version"], **c[1]}, headers=ORIGIN).status_code, calls))
    assert sorted(codes) == [200] + [409] * 5
    after = see(signed_in, message)
    assert (after["status"] == "approved") != (after["closed_kind"] == "typed")


def test_what_cannot_be_closed(signed_in, settings):  # noqa: F811
    waiting = send(signed_in).json()["id"]
    assert close(signed_in, waiting).status_code == 409
    handle(settings, ORDER)
    assert close(signed_in, waiting, kind="handled").status_code == 422  # an order is never only "handled"
    assert close(signed_in, waiting, kind="gone").status_code == 422
    ready(signed_in, waiting)
    assert close(signed_in, waiting).status_code == 409
    assert close(signed_in, 99999, version=None).status_code == 404


def test_closing_needs_a_login(client):
    assert client.post("/api/messages/1/close", json={"version": 1, "closings": 0, "kind": "typed"}, headers=ORIGIN).status_code == 401
    assert client.post("/api/messages/1/reopen", json={"version": 1, "closings": 1}, headers=ORIGIN).status_code == 401


# R-10 with R-21
def test_a_draft_nearby_is_told_and_told_again_after_putting_back(signed_in, settings):  # noqa: F811
    first, second = new(signed_in, settings, ORDER), new(signed_in, settings, ORDER)
    note, = see(signed_in, second)["draft"]["notes"]
    draft = see(signed_in, second)["draft"]
    signed_in.post(f"/api/drafts/{draft['id']}/notes/{note['id']}/confirm", json={"version": draft["version"]}, headers=ORIGIN)
    assert asks(signed_in, second) == []
    close(signed_in, first)
    assert asks(signed_in, second) == [TYPED]
    act(signed_in, first, "reopen")
    assert asks(signed_in, second) == [OPEN]


def test_a_message_that_comes_after_the_closing_is_told(signed_in, settings):  # noqa: F811
    close(signed_in, new(signed_in, settings, ORDER))
    assert asks(signed_in, new(signed_in, settings, ORDER)) == [TYPED]


def test_the_ordinary_note_stays_while_another_open_message_is_left(signed_in, settings):  # noqa: F811
    first, _, third = (new(signed_in, settings, ORDER) for _ in range(3))
    close(signed_in, first)
    assert sorted(asks(signed_in, third)) == sorted([OPEN, TYPED])


@pytest.mark.parametrize("kind, told", [("handled", []), ("typed", [TYPED])])
def test_not_an_order_warns_only_when_it_was_typed_as_one(signed_in, settings, kind, told):  # noqa: F811
    question = new(signed_in, settings, kind="not_order")
    order = new(signed_in, settings, ORDER)
    assert asks(signed_in, order) == []
    assert close(signed_in, question, kind=kind).status_code == 200
    assert asks(signed_in, order) == told
    act(signed_in, question, "reopen")
    assert asks(signed_in, order) == []
    close(signed_in, question, kind=kind)
    assert asks(signed_in, new(signed_in, settings, ORDER)).count(TYPED) == len(told)


def test_the_day_shows_closed_messages_apart(signed_in, settings):  # noqa: F811
    drafted, question, typed_question, left = (new(signed_in, settings, ORDER, phone="+972000000001"), new(signed_in, settings, kind="not_order"),
                                               new(signed_in, settings, kind="not_order"), new(signed_in, settings, kind="not_order"))
    new(signed_in, settings, ORDER, phone="+972000000008")
    close(signed_in, drafted)
    close(signed_in, question, kind="handled")
    close(signed_in, typed_question)
    counts = signed_in.get("/api/day").json()
    counts.pop("date")
    assert counts == {"received": 5, "approved_unchanged": 0, "approved_corrected": 0, "typed_with_draft": 1, "typed_without_draft": 1,
                      "handled": 1, "manual": 1, "waiting": 1}
    for message in (drafted, question, typed_question):
        act(signed_in, message, "reopen")
    counts = signed_in.get("/api/day").json()
    assert (counts["typed_with_draft"], counts["typed_without_draft"], counts["handled"], counts["manual"], counts["waiting"]) == (0, 0, 0, 3, 2)
    assert left in ids(signed_in, False)

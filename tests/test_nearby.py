"""R-10: the page of a message lists the other orders of the customer within 2 hours."""
import pytest

from app.db import connect
from tests.test_api import ORIGIN, filled, handle, send, signed_in  # noqa: F401 (fixture)
from tests.test_closing import ORDER, act, close, new, see
from tests.test_corrections import log
from tests.test_report import ready


def listed(client, message):
    return [other["id"] for other in see(client, message)["nearby"]]


def at(settings, message, when):
    with connect(settings.db_path) as con:
        con.execute("UPDATE messages SET received_at = ? WHERE id = ?", (when, message))


def test_two_orders_list_each_other_with_what_she_needs_to_choose(signed_in, settings):  # noqa: F811
    first, second = new(signed_in, settings, ORDER), new(signed_in, settings, ORDER)
    assert (listed(signed_in, first), listed(signed_in, second)) == ([second], [first])
    other, shown = see(signed_in, second)["nearby"][0], see(signed_in, first)
    assert {key: other[key] for key in ("received_at", "customer", "text", "status", "status_text")} == {
        key: shown[key] for key in ("received_at", "customer", "text", "status", "status_text")}
    assert other["customer"] and other["text"]


@pytest.mark.parametrize("when, near", [("2026-12-24T10:00:00Z", True), ("2026-12-24T10:00:01Z", False),
                                        ("2026-12-24T06:00:00Z", True), ("2026-12-24T05:59:59Z", False)])
def test_two_hours_is_the_limit_on_both_sides(signed_in, settings, when, near):  # noqa: F811
    first, second = new(signed_in, settings, ORDER), new(signed_in, settings, ORDER)
    at(settings, first, "2026-12-24T08:00:00Z")
    at(settings, second, when)
    assert (listed(signed_in, first), listed(signed_in, second)) == (([second], [first]) if near else ([], []))


def test_another_customer_is_not_listed_and_several_are_in_order_of_time(signed_in, settings):  # noqa: F811
    new(signed_in, settings, ORDER, phone="+972000000008")
    first, second, third = (new(signed_in, settings, ORDER) for _ in range(3))
    for message, when in ((first, "2026-12-24T09:00:00Z"), (second, "2026-12-24T08:30:00Z"), (third, "2026-12-24T08:00:00Z")):
        at(settings, message, when)
    assert listed(signed_in, second) == [third, first] and listed(signed_in, first) == [third, second]


def test_it_is_listed_after_approval_and_after_closing(signed_in, settings):  # noqa: F811
    first, second, third = (new(signed_in, settings, ORDER) for _ in range(3))
    close(signed_in, first)
    ready(signed_in, second)
    assert [(o["id"], o["status_text"]) for o in see(signed_in, third)["nearby"]] == [(first, "הוקלדה ידנית"), (second, "אושרה")]
    assert listed(signed_in, first) == [second, third] and listed(signed_in, second) == [first, third]


def test_a_message_that_is_not_an_order_is_listed_only_while_typed_as_one(signed_in, settings):  # noqa: F811
    question = send(signed_in).json()["id"]
    order = send(signed_in).json()["id"]
    assert listed(signed_in, order) == [question]  # still being prepared: nobody knows yet
    handle(settings, kind="not_order")
    handle(settings, ORDER)
    assert listed(signed_in, order) == [] and listed(signed_in, question) == [order]
    close(signed_in, question, kind="handled")
    assert listed(signed_in, order) == []
    act(signed_in, question, "reopen")
    close(signed_in, question)
    assert listed(signed_in, order) == [question]
    act(signed_in, question, "reopen")
    assert listed(signed_in, order) == []


def test_a_message_that_went_back_to_the_queue_is_still_listed(signed_in, settings):  # noqa: F811
    first, second = new(signed_in, settings, ORDER, phone="+972000000099"), new(signed_in, settings, ORDER, phone="+972000000099")
    assert see(signed_in, first)["nearby"][0]["customer"] is None  # an unknown phone: the phones are compared
    act(signed_in, second, "customer", customer_id=1)
    assert see(signed_in, second)["status"] == "queued" and listed(signed_in, first) == [second]
    handle(settings)
    act(signed_in, first, "customer", customer_id=2)
    handle(settings)
    assert listed(signed_in, first) == listed(signed_in, second) == []  # two customers


def test_the_list_stays_after_the_note_was_confirmed_and_looking_changes_nothing(signed_in, settings):  # noqa: F811
    first, second = new(signed_in, settings, ORDER), new(signed_in, settings, ORDER)
    before = see(signed_in, first)
    see(signed_in, second)
    assert see(signed_in, first) == before and log(settings.db_path) == []
    note, = before["draft"]["notes"]
    assert not note["confirmed"]
    signed_in.post(f"/api/drafts/{before['draft']['id']}/notes/{note['id']}/confirm", json={"version": before["version"]}, headers=ORIGIN)
    after = see(signed_in, first)
    assert after["draft"]["notes"][0]["confirmed"] and listed(signed_in, first) == [second]

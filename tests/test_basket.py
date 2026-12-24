import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.basket import PastOrder, load_history, usual_basket
from app.config import ROOT
from app.db import connect, init_db
from app.seed import load_samples
from tests import test_sample_data as sample

NOW = datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)


def orders(*lines, days=None):
    """Oldest first, one a week, the last one yesterday."""
    ages = days or [1 + 7 * i for i in range(len(lines))][::-1]
    return [PastOrder(NOW - timedelta(days=age), dict(line)) for age, line in zip(ages, lines, strict=True)]


def test_three_of_the_last_five_is_in_and_two_is_out():
    history = orders({"in": 1, "out": 1}, {"in": 1, "out": 1}, {"in": 1}, {"x": 1}, {"y": 1})
    assert usual_basket(history, NOW) == {"in": 1}


def test_a_sixth_order_back_does_not_count():
    history = orders({"a": 1}, {"a": 1}, {"a": 1}, {"b": 1}, {"b": 1}, {"b": 1})
    assert usual_basket(history, NOW) == {"b": 1}


@pytest.mark.parametrize("age, basket", [
    (timedelta(days=90), {"a": 1}), (timedelta(days=90, seconds=1), {}), (timedelta(days=91), {})])
def test_ninety_days_is_in_and_more_is_out(age, basket):
    history = orders({"a": 1}, {"a": 1}) + [PastOrder(NOW - age, {"a": 1})]
    assert usual_basket(history, NOW) == basket


def test_three_orders_can_make_a_basket_and_two_cannot():
    assert usual_basket(orders({"a": 2}, {"a": 2}, {"a": 2}), NOW) == {"a": 2}
    assert usual_basket(orders({"a": 2}, {"a": 2}), NOW) == {}
    assert usual_basket([], NOW) == {}


def test_four_orders_still_need_three_appearances():
    assert usual_basket(orders({"a": 1, "b": 1}, {"a": 1, "b": 1}, {"a": 1}, {"c": 1}), NOW) == {"a": 1}


def test_the_most_frequent_quantity_wins_over_the_most_recent():
    assert usual_basket(orders({"a": 4}, {"a": 4}, {"a": 9}), NOW) == {"a": 4}


def test_a_tie_takes_the_most_recent_quantity_whatever_the_order_of_the_rows():
    history = orders({"a": 7}, {"a": 7}, {"a": 3}, {"a": 3})
    assert usual_basket(history, NOW) == usual_basket(history[::-1], NOW) == {"a": 3}
    assert usual_basket(orders({"a": 1}, {"a": 2}, {"a": 3}), NOW) == {"a": 3}


def test_enough_orders_without_a_repeated_product_give_no_basket():
    assert usual_basket(orders({"a": 1}, {"b": 1}, {"c": 1}, {"d": 1}, {"e": 1}), NOW) == {}


def test_orders_after_the_message_do_not_count():
    history = orders({"a": 1}, {"a": 1}) + [PastOrder(NOW + timedelta(hours=1), {"a": 1})]
    assert usual_basket(history, NOW) == {}


def test_an_order_at_the_time_of_the_message_does_not_count():
    assert usual_basket(orders({"a": 1}, {"a": 1}) + [PastOrder(NOW, {"a": 1})], NOW) == {}


def test_two_orders_of_the_same_second_are_ordered_by_id():
    history = [PastOrder(NOW - timedelta(days=9), {"a": 7}, 1), PastOrder(NOW - timedelta(days=1), {"a": 5}, 2),
               PastOrder(NOW - timedelta(days=1), {"a": 9}, 3)]
    assert usual_basket(history, NOW) == usual_basket(history[::-1], NOW) == {"a": 9}


def test_a_clock_change_does_not_move_the_ninety_days():
    at = datetime(2026, 12, 24, 16, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
    old = PastOrder(at.astimezone(timezone.utc) - timedelta(days=90, minutes=30), {"a": 1})
    recent = [PastOrder(at - timedelta(days=d), {"a": 1}) for d in (1, 2)]
    assert usual_basket([old, *recent], at) == {}


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = tmp_path_factory.mktemp("basket") / "samples.db"
    init_db(path)
    load_samples(path)
    with connect(path) as connection:
        yield connection


@pytest.mark.parametrize("code", sample.CUSTOMERS)
def test_sample_customers_from_the_database(con, code):
    customer_id = con.execute("SELECT id FROM customers WHERE priority_code = ?", (code,)).fetchone()[0]
    history = load_history(con, customer_id, NOW)
    assert len(history) <= len(sample.orders_of(code)) and all(o.lines for o in history)
    assert usual_basket(history, NOW) == sample.usual_basket(code)


def test_history_belongs_to_one_customer_and_one_window(con):
    ids = [r[0] for r in con.execute("SELECT id FROM customers")]
    total = con.execute("SELECT count(*) FROM past_orders WHERE ordered_at >= '2026-09-25T16:00:00Z'"
                        " AND ordered_at < '2026-12-24T16:00:00Z'").fetchone()[0]
    assert sum(len(load_history(con, i, NOW)) for i in ids) == total > 400


def test_expected_basket_lines_of_the_answer_key(con):
    messages = {m["id"]: m for m in json.loads((ROOT / "data" / "messages.json").read_text(encoding="utf-8"))}
    checked = 0
    for x in json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8")):
        if not x.get("basket_lines"):
            continue
        code = x["customer"] or x["then_choose"]
        customer_id = con.execute("SELECT id FROM customers WHERE priority_code = ?", (code,)).fetchone()[0]
        at = datetime.fromisoformat(messages[x["id"]]["received_at"])
        basket = usual_basket(load_history(con, customer_id, at), at)
        assert {b["sku"]: b["quantity"] for b in x["basket_lines"]}.items() <= basket.items()
        checked += 1
    assert checked >= 5

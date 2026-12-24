"""The answers are written before the product runs, so these tests check that they are possible at all."""
import json
from collections import defaultdict
from datetime import datetime, timedelta

import pytest

from app.config import ROOT
from tests.test_sample_data import CATALOG, CUSTOMERS, ORDERS, usual_basket

MESSAGES = json.loads((ROOT / "data" / "messages.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8"))
PAIRS = [pytest.param(m, x, id=m["id"]) for m, x in zip(MESSAGES, EXPECTED)]



def when(message):
    return datetime.fromisoformat(message["received_at"])


def biggest_in_90_days(code, message):
    """The largest quantity of each product, 90 days back from the message."""
    since, best = when(message) - timedelta(days=90), defaultdict(float)
    for (customer, at), lines in ORDERS.items():
        if customer == code and since <= datetime.fromisoformat(at) < when(message):
            for sku, quantity in lines.items():
                best[sku] = max(best[sku], quantity)
    return best


def test_same_ids_in_both_files_and_no_repeats():
    assert [m["id"] for m in MESSAGES] == [x["id"] for x in EXPECTED]
    assert len({m["id"] for m in MESSAGES}) == len(MESSAGES) >= 40


def test_the_set_covers_the_languages_the_rules_and_the_hard_cases():
    tags = [t for x in EXPECTED for t in x["tags"]]
    assert tags.count("arabic") >= 3 and tags.count("russian") >= 3 and tags.count("typo") >= 1
    assert sum(m["kind"] == "audio" for m in MESSAGES) >= 5
    for rule in ("R-02", "R-03", "R-04", "R-05", "R-06", "R-07", "R-08", "R-12", "R-13", "R-14", "R-15", "R-16"):
        assert rule in tags, rule


def test_hard_cases_must_pass():
    for x in EXPECTED:
        if {"ambiguous", "unknown-product", "inactive", "injection"} & set(x["tags"]):
            assert x["must_pass"], x["id"]


@pytest.mark.parametrize("m, x", PAIRS)
def test_customer_matches_the_phone(m, x):
    owners = [code for code, c in CUSTOMERS.items() if c["phone"] == m["phone"]]
    assert x["customer"] == (owners[0] if len(owners) == 1 else None)
    assert ("then_choose" in x) == (len(owners) != 1)
    if len(owners) > 1:
        assert x["then_choose"] in owners


@pytest.mark.parametrize("m, x", PAIRS)
def test_words_are_in_the_message(m, x):
    for item in x["lines"] + x["remove"]:
        assert item["words"] in m["text"]


@pytest.mark.parametrize("m, x", PAIRS)
def test_answers_follow_the_rules_and_the_history(m, x):
    code = x["customer"] or x["then_choose"]
    best, basket = biggest_in_90_days(code, m), usual_basket(code)
    for line in x["lines"]:
        sku, quantity, colour, why = line["sku"], line["quantity"], line["colour"], line.get("why", "")
        assert (colour == "green") == (not why)
        for candidate in line.get("candidates", []):
            assert CATALOG[candidate]["active"] == "1"
        if sku is None:
            assert colour == "red"
            continue
        product = CATALOG[sku]
        assert product["active"] == "1"
        if quantity is None:
            assert colour == "red"
        elif product["unit"] == 'ק"ג':
            assert quantity > 0 and quantity * 2 == int(quantity * 2)
        else:
            assert quantity >= 1 and quantity == int(quantity)
        if line["said_unit"] and line["said_unit"] != product["unit"]:
            assert colour == "red" and quantity is None
        if x["usual"] and sku in basket:
            assert quantity == basket[sku] + line["said_quantity"] and colour == "yellow"
        elif line["said_quantity"] is None and quantity is not None:
            assert quantity == basket[sku] and colour == "yellow"
        if quantity is not None and (sku not in best or quantity > 3 * best[sku]):
            assert colour == "yellow"
        if why == "new to this customer":
            assert sku not in best
        if why == "several products, one bought in 90 days":
            assert [c for c in line["candidates"] if c in best] == [sku]
        if why == "several products":
            assert sum(c in best for c in line["candidates"]) != 1


@pytest.mark.parametrize("m, x", PAIRS)
def test_removed_products_match_the_basket(m, x):
    basket = usual_basket(x["customer"] or x["then_choose"])
    for item in x["remove"]:
        if item["result"] == "removed":
            assert item["sku"] in basket
        elif item["result"] == "several":
            assert len(item["candidates"]) >= 2 and set(item["candidates"]) <= set(basket)
        else:
            assert item["result"] == "not_in_basket" and item["sku"] is None
    if x["usual"]:
        assert (x["status"] == "manual") == (not basket)


@pytest.mark.parametrize("m, x", PAIRS)
def test_messages_of_one_customer_are_far_apart_unless_that_is_the_case(m, x):
    near = [o for o in MESSAGES if o["phone"] == m["phone"] and o is not m and abs(when(o) - when(m)) <= timedelta(hours=2)]
    assert bool(near) == ("confirm: another message" in x["notes"])


def test_manual_messages_have_no_lines_and_a_reason():
    for x in EXPECTED:
        if x["status"] == "manual":
            assert x["lines"] == [] and x["reason"]
        assert (x["message_kind"] == "not_order") == (x.get("reason") == "not an order")

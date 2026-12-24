"""The answers are written before the product runs, so these tests check that they are possible at all."""
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import pytest

from app.config import ROOT
from tests.test_sample_data import CATALOG, CUSTOMERS, ORDERS, usual_basket

MESSAGES = json.loads((ROOT / "data" / "messages.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8"))
WHY = {
    "new to this customer", "more than 3x", "quantity missing", "quantity missing, usual proposed", "unit differs", "inactive",
    "not in the catalogue", "several products", "several products, one bought in 90 days", "usual 3 + 2",
    "not a whole number", "not a whole or half",
}
OWNERS = defaultdict(set)  # nickname -> active products
for product in CATALOG.values():
    if product["active"] == "1":
        for alias in product["aliases"].split(";"):
            OWNERS[alias].add(product["sku"])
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


@pytest.mark.parametrize("m, x", PAIRS)
def test_usual_basket_lines_are_complete(m, x):
    basket = usual_basket(x["customer"] or x["then_choose"])
    if not x["usual"] or x["status"] == "manual":
        assert "basket_lines" not in x
        return
    removed = {r["sku"] for r in x["remove"] if r["result"] == "removed"}
    several = {c for r in x["remove"] for c in r.get("candidates", [])}
    named = {line["sku"] for line in x["lines"]}
    assert {b["sku"]: b["quantity"] for b in x["basket_lines"]} == {s: q for s, q in basket.items() if s not in removed | named}
    assert all(b["colour"] == ("yellow" if b["sku"] in several else "green") for b in x["basket_lines"])


@pytest.mark.parametrize("m, x", PAIRS)
def test_colour_reason_and_quantity_agree(m, x):
    for line in x["lines"]:
        why, said, owners = line.get("why"), line["said_quantity"], OWNERS.get(line["words"], set())
        assert why is None or why in WHY
        if len(owners) > 1:
            assert why in ("several products", "several products, one bought in 90 days")
            assert set(line["candidates"]) == owners
        elif len(owners) == 1:
            assert line["sku"] in owners
        assert ("candidates" in line) == bool(why and why.startswith("several"))
        if why in ("not in the catalogue", "inactive", "several products"):
            assert line["sku"] is None and not (why == "not in the catalogue" and owners)
        else:
            assert line["sku"]
        if said is not None and line["quantity"] is not None and not (why or "").startswith("usual"):
            assert line["quantity"] == said
        if why == "inactive":
            off = CATALOG[line["inactive_sku"]]
            assert off["active"] == "0" and off["category"] == line["suggest_category"]
            assert line["words"] in off["aliases"].split(";")


@pytest.mark.parametrize("m, x", PAIRS)
def test_nothing_in_the_message_is_left_out(m, x):
    if "injection" not in x["tags"] and x["status"] == "ready":
        text = m["text"].replace("10 יחידות", "")
        digits = Counter(int(n) for n in re.findall(r"\d+", text))
        assert digits <= Counter(line["said_quantity"] for line in x["lines"])
    assert bool(x["remove"]) == ("בלי" in m["text"])
    # a message with an order in it has lines or asks for the usual
    assert (x["status"] == "ready") == bool(x["lines"] or x.get("basket_lines"))


@pytest.mark.parametrize("m, x", PAIRS)
def test_notes_match_the_case(m, x):
    notes = set(x["notes"])
    assert notes <= {"confirm: not in basket", "confirm: another message", "confirm: rest of the message", "customer note"}
    assert ("confirm: not in basket" in notes) == any(r["result"] == "not_in_basket" for r in x["remove"])
    assert ("confirm: rest of the message" in notes) == (x["message_kind"] == "mixed") == ("mixed" in x["tags"])
    assert ("customer note" in notes) == ("injection" in x["tags"])
    assert (x["message_kind"] == "not_order") == ("R-12" in x["tags"] and "mixed" not in x["tags"])


@pytest.mark.parametrize("m, x", PAIRS)
def test_removed_words_point_at_the_right_products(m, x):
    basket = usual_basket(x["customer"] or x["then_choose"])
    for item in x["remove"]:
        word = item["words"].removeprefix("ה")
        hits = {sku for sku in basket if word in CATALOG[sku]["name"] or word in CATALOG[sku]["aliases"].split(";")}
        expected = {"removed": 1, "not_in_basket": 0}.get(item["result"], len(item.get("candidates", [])))
        assert len(hits) == expected and hits == set(item.get("candidates") or ([item["sku"]] if item["sku"] else []))


def test_typos_are_not_in_the_catalogue():
    typos = [line["words"] for x in EXPECTED if "typo" in x["tags"] for line in x["lines"]]
    assert len(typos) >= 8 and not [w for w in typos if w in OWNERS]


@pytest.mark.parametrize("m, x", PAIRS)
def test_a_missing_quantity_takes_the_usual_one(m, x):
    basket = usual_basket(x["customer"] or x["then_choose"])
    for line in x["lines"]:
        if line["said_quantity"] is None and line["sku"] in basket:
            assert (line["quantity"], line["colour"]) == (basket[line["sku"]], "yellow")


def test_special_lines_keep_their_reason():
    off = {a for p in CATALOG.values() if p["active"] == "0" for a in p["aliases"].split(";")}
    for x in EXPECTED:
        reasons = [line.get("why") for line in x["lines"]]
        assert ("unknown-product" in x["tags"]) == ("not in the catalogue" in reasons), x["id"]
        for line in x["lines"]:
            if line["words"] in off - set(OWNERS):
                assert line.get("why") == "inactive", x["id"]
    # the customer's unit is only in the text, so these four are written down by hand
    assert {x["id"] for x in EXPECTED for line in x["lines"] if line.get("why") == "unit differs"} == {"m12", "m13", "m47", "m53"}

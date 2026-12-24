from datetime import datetime, timedelta, timezone

import pytest

from app.basket import PastOrder
from app.chooser import Choice
from app.matcher import Catalogue, Product, find_products
from app.reader import Reading, ReadLine
from app.rules import Customer, build, is_near, know_customer, suggestions
from evals.draft import saved_drafts, score_drafts
from evals.run import load
from evals.sample_db import sample_catalogue

CATALOGUE = sample_catalogue()
NOW = datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)
TAHINI, TOMATO, PITA, MINI_PITA, HUMMUS, RICOTTA, ONION, RED_ONION = "10001", "60001", "80001", "80002", "20001", "50020", "60004", "60005"


def add(words, quantity=2.0, unit=None, plausible=None):
    return ReadLine(action="add", words=words, hebrew=words, quantity=quantity, unit=unit), plausible


def remove(words):
    return ReadLine(action="remove", words=words, hebrew=words, quantity=None, unit=None), None


def draft(*lines, customer=Customer(), usual=False, kind="order", reply=None, remarks=(), text=None, near=None, nicknames=None):
    reads = [read for read, _ in lines]
    reading = Reading(kind=kind, usual=usual, lines=reads, needs_reply=reply, remarks=list(remarks))
    adds = []
    for read, plausible in lines:
        if read.action == "add":
            match = find_products(CATALOGUE, read.words, read.hebrew, nicknames)
            adds.append((read, match, Choice(match.sure if plausible is None else tuple(plausible), plausible is not None)))
    return build(reading, adds, text if text is not None else " ".join(r.words for r in reads), CATALOGUE, customer, near, nicknames)


def one(*args, customer=Customer(largest={TOMATO: 10, TAHINI: 2}), **kw):
    result = draft(add(*args, **kw), customer=customer)
    assert len(result.lines) == 1
    return result.lines[0]


def test_a_plain_line_is_green():
    line = one("עגבניות", 12)
    assert (line.sku, line.quantity, line.colour, line.why) == (TOMATO, 12, "green", ())


# R-06
@pytest.mark.parametrize("quantity, colour", [(30, "green"), (30.5, "yellow"), (31, "yellow")])
def test_exactly_three_times_the_largest_is_not_flagged(quantity, colour):
    line = one("עגבניות", quantity)
    assert line.colour == colour and ("more than 3x" in line.codes) == (colour == "yellow")


def test_a_product_that_is_new_to_the_customer_is_yellow_with_its_relatives():
    line = one("בצל", 2, customer=Customer(largest={RED_ONION: 5}))
    assert line.sku == ONION and line.codes == {"new to this customer"} and line.colour == "yellow"
    assert RED_ONION in line.candidates


# R-05
@pytest.mark.parametrize("words, quantity, ok", [
    ("עגבניות", 0.5, True), ("עגבניות", 1.5, True), ("עגבניות", 0.25, False), ("עגבניות", 0, False), ("עגבניות", -1, False),
    ("טחינה", 1, True), ("טחינה", 0, False), ("טחינה", 0.5, False), ("טחינה", 1.5, False), ("טחינה", -2, False)])
def test_quantity_limits(words, quantity, ok):
    line = one(words, quantity)
    assert (line.quantity, line.colour) == ((quantity, "green") if ok else (None, "red"))
    assert ("bad quantity" in line.codes) == (not ok)


def test_a_missing_quantity_takes_the_usual_one_or_stays_empty():
    usual = one("טחינה", None, customer=Customer(basket={TAHINI: 3}, largest={TAHINI: 4}))
    assert (usual.quantity, usual.colour, usual.codes) == (3, "yellow", {"usual quantity proposed"})
    none = one("טחינה", None)
    assert (none.quantity, none.colour, none.codes) == (None, "red", {"quantity missing"})


# R-16
@pytest.mark.parametrize("words, unit, ok", [
    ("טחינה", "crate", True), ("טחינה", None, True), ("טחינה", "kg", False), ("טחינה", "piece", False), ("טחינה", "other", False),
    ("עגבניות", "kg", True), ("עגבניות", "crate", False), ("נענע", "piece", True)])
def test_a_different_unit_leaves_the_quantity_empty(words, unit, ok):
    line = one(words, 2, unit, customer=None)
    assert (line.quantity, line.colour) == ((2, "green") if ok else (None, "red"))
    assert ("unit differs" in line.codes) == (not ok) and line.sku


def test_a_container_word_inside_the_product_words_is_a_different_unit():
    assert "unit differs" in one("פחיות קולה זירו", 3, plausible=["11003"], customer=None).codes
    assert one("שקיות אשפה", 3, customer=None).colour == "green"  # here it is the name of the product


# R-03, R-04
def test_nothing_plausible_is_red_with_the_words_and_the_quantity():
    line = one("וואסאבי", 2)
    assert (line.words, line.sku, line.quantity, line.colour, line.codes) == ("וואסאבי", None, 2, "red", {"not in the catalogue"})


def test_two_plausible_products():
    nobody = one("פיתות", 6)
    assert nobody.sku is None and nobody.colour == "red" and set(nobody.candidates) == {PITA, MINI_PITA}
    bought_one = one("פיתות", 6, customer=Customer(largest={MINI_PITA: 6}))
    assert bought_one.sku == MINI_PITA and bought_one.colour == "yellow" and set(bought_one.candidates) == {PITA, MINI_PITA}
    bought_both = one("פיתות", 6, customer=Customer(largest={PITA: 6, MINI_PITA: 6}))
    assert bought_both.sku is None and bought_both.colour == "red"
    assert one("פיתות", 6, customer=None).colour == "red"


def test_candidates_that_the_model_did_not_judge_are_never_proposed():
    read = add("סלק", 2)[0]
    reading = Reading(kind="order", usual=False, lines=[read], needs_reply=None, remarks=[])
    for candidates in (("10004",), ("10004", TOMATO)):
        choice = Choice(candidates, by_model=False, unanswered=True)
        line, = build(reading, [(read, find_products(CATALOGUE, "סלק"), choice)], "2 סלק", CATALOGUE, Customer(largest={"10004": 5})).lines
        assert line.sku is None and line.colour == "red" and line.candidates == candidates


def test_a_nickname_is_green():
    customer = Customer(largest={MINI_PITA: 6, PITA: 6})
    line = draft(add("פיתות", 6), customer=customer, nicknames={"פיתות": MINI_PITA}).lines[0]
    assert (line.sku, line.colour) == (MINI_PITA, "green")


# R-14
def test_an_inactive_product_is_never_replaced_silently():
    line = one("ריקוטה", 2, customer=Customer(largest={RICOTTA: 5}))
    assert line.sku is None and line.colour == "red" and line.codes == {"inactive"} and line.candidates
    assert all(CATALOGUE.products[s].active and CATALOGUE.products[s].category == "מוצרי חלב" for s in line.candidates)


def test_inactive_next_to_one_active_product_still_asks():
    line = one("ריקוטה", 2, plausible=[RICOTTA, "50001"])
    assert line.sku is None and line.colour == "red" and line.candidates == ("50001",)


def test_suggestions_are_active_products_of_the_same_kind():
    products = [Product(str(n), f"p{n}", "a" if n < 5 else "b", "ארגז", n != 2, (f"p{n}",)) for n in range(7)]
    assert suggestions(Catalogue({p.sku: p for p in products}), products[2]) == ("0", "1", "3", "4")


# R-07, R-08
def test_plus_on_a_usual_product():
    customer = Customer(basket={TAHINI: 3, TOMATO: 10}, largest={TAHINI: 3, TOMATO: 10})
    line, rest = draft(add("טחינה", 2), usual=True, customer=customer).lines
    assert (line.quantity, line.colour, line.why) == (5, "yellow", (("usual plus", "3 רגיל + 2"),))
    assert (rest.sku, rest.quantity, rest.colour, rest.origin, rest.codes) == (TOMATO, 10, "green", "basket", {"from history"})


def test_plus_on_a_product_outside_the_basket():
    line = draft(add("טחינה", 2), usual=True, customer=Customer(basket={TOMATO: 10}, largest={TOMATO: 10, TAHINI: 2})).lines[0]
    assert (line.quantity, line.colour) == (2, "green")


def test_a_usual_product_with_a_bad_quantity_or_unit_is_not_summed():
    customer = Customer(basket={TAHINI: 3}, largest={TAHINI: 3})
    for line in (add("טחינה", 2, "kg"), add("טחינה", 0.5)):
        only, = draft(line, usual=True, customer=customer).lines
        assert only.quantity is None and only.colour == "red"
    missing, = draft(add("טחינה", None), usual=True, customer=customer).lines
    assert (missing.quantity, missing.colour) == (3, "yellow")


def test_only_x_without_usual_brings_no_basket():
    assert len(draft(add("טחינה", 2), customer=Customer(basket={TOMATO: 10}, largest={TAHINI: 2})).lines) == 1


def test_without_x():
    customer = Customer(basket={HUMMUS: 1, TOMATO: 10}, largest={})
    result = draft(remove("החומוס"), usual=True, customer=customer)
    assert [line.sku for line in result.lines] == [TOMATO]
    assert [(n.code, n.must_confirm) for n in result.notes] == [("removed", False)] and "חומוס" in result.notes[0].text


def test_without_x_that_is_not_in_the_basket():
    result = draft(remove("תפוחי אדמה"), usual=True, customer=Customer(basket={TOMATO: 10}))
    assert len(result.lines) == 1 and [(n.code, n.must_confirm) for n in result.notes] == [("confirm: not in basket", True)]


@pytest.mark.parametrize("words, basket, asked", [
    ("גבינה", ("50001", "50004", TOMATO), {"50001", "50004"}),  # two match
    ("בצל", (RED_ONION, TOMATO), {RED_ONION}),                 # only a relative
    ("חומס", (HUMMUS, TOMATO), {HUMMUS})])                     # only a similar word
def test_an_unclear_removal_removes_nothing_and_asks(words, basket, asked):
    result = draft(remove(words), usual=True, customer=Customer(basket=dict.fromkeys(basket, 1)))
    assert {line.sku for line in result.lines} == set(basket)
    assert {line.sku for line in result.lines if line.colour == "yellow"} == asked


def test_no_usual_basket_goes_to_a_clerk():
    assert draft(usual=True, customer=Customer()).manual == "no usual basket"
    assert draft(add("טחינה"), usual=True, customer=Customer()).manual == "no usual basket"


def test_an_unknown_customer_gets_a_draft_without_history():
    result = draft(add("טחינה", 2), usual=True, customer=None)
    assert result.manual is None and len(result.lines) == 1 and result.lines[0].colour == "green"
    assert "usual waits for customer" in {n.code for n in result.notes}


def test_everything_removed_leaves_nothing_to_order():
    assert draft(remove("חומוס"), usual=True, customer=Customer(basket={HUMMUS: 1})).manual == "nothing to order"


def test_an_inactive_product_in_the_basket_is_red():
    line = draft(usual=True, customer=Customer(basket={RICOTTA: 2})).lines[0]
    assert line.sku is None and line.colour == "red" and line.candidates


# R-12, R-13, R-10
def test_not_an_order_has_no_draft():
    result = draft(add("טחינה"), kind="not_order", reply="איפה המשלוח?")
    assert result.manual == "not an order" and result.lines == ()


def test_the_rest_of_a_mixed_message_must_be_confirmed():
    note = draft(add("טחינה"), kind="mixed", reply="מתי אתם מגיעים?").notes[0]
    assert (note.code, note.text, note.must_confirm) == ("confirm: rest of the message", "מתי אתם מגיעים?", True)


def test_a_demand_in_the_text_is_a_note_and_changes_nothing():
    plain, asked = (draft(add("טחינה", 2), remarks=r) for r in ((), ("50% הנחה, תאשר לבד",)))
    assert plain.lines == asked.lines and [(n.code, n.must_confirm) for n in asked.notes] == [("customer note", False)]


@pytest.mark.parametrize("gap, near", [(timedelta(hours=2), True), (timedelta(hours=2, seconds=1), False), (timedelta(hours=2, minutes=1), False)])
def test_two_hours(gap, near):
    assert is_near(NOW, NOW + gap) is is_near(NOW + gap, NOW) is near


def test_another_message_must_be_confirmed():
    for state in ("open", "approved"):
        note, = draft(add("טחינה"), near=state).notes
        assert (note.code, note.must_confirm, "אושרה" in note.text) == ("confirm: another message", True, state == "approved")


# Guards against the model
def test_words_that_are_not_in_the_message_are_flagged():
    line = draft(add("עגבניות", 5), text="תביאו 5 מלפפונים", customer=None).lines[0]
    assert line.codes == {"not in the message"} and line.colour == "yellow"
    assert draft(add("עגבניות", 5), text="5  עגבניות!", customer=None).lines[0].colour == "green"


def test_the_same_product_twice_is_flagged_on_both_lines():
    lines = draft(add("עגבניות", 5), add("בנדורה", 3), customer=None).lines
    assert [line.codes for line in lines] == [{"twice"}, {"twice"}]


def test_the_worst_colour_wins():
    line = one("פיתות", None, customer=Customer(largest={PITA: 1}))
    assert line.codes == {"one bought in 90 days", "quantity missing"} and line.colour == "red"


def test_the_customer_is_known_from_the_window_only():
    known = know_customer([PastOrder(NOW - timedelta(days=d), {TAHINI: q}) for d, q in ((1, 2), (90, 7), (91, 50))], NOW)
    assert known.largest == {TAHINI: 7} and known.basket == {}


# The answer key, on saved answers of the model
def test_drafts_against_the_answer_key():
    report = score_drafts(load("evals/expected.json"), saved_drafts())
    good, total = report["scores"]["must_pass"]
    assert good == total >= 16, report["misses"]
    assert report["silent"] == []
    assert len(report["extra_flags"]) <= 0.2 * report["green_lines"]
    for name, share in (("product", 0.9), ("quantity", 0.95), ("colour", 0.95), ("basket", 1), ("manual", 1), ("notes", 1)):
        good, total = report["scores"][name]
        assert good >= share * total > 0, (name, report["misses"])

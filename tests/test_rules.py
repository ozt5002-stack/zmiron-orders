from datetime import datetime, timedelta, timezone

from zoneinfo import ZoneInfo

import pytest

from app.basket import PastOrder
from app.chooser import Choice
from app.matcher import Catalogue, Product, find_products
from app.reader import Reading, ReadLine
from app.rules import Customer, build, is_near, know_customer, suggestions, without_twin
from evals.draft import saved_drafts, score_drafts
from evals.run import load
from evals.sample_db import sample_catalogue

CATALOGUE = sample_catalogue()
NOW = datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)
TAHINI, TOMATO, PITA, MINI_PITA, HUMMUS, RICOTTA, ONION, RED_ONION = "10001", "60001", "80001", "80002", "20001", "50020", "60004", "60005"


def add(words, quantity=2.0, unit=None, plausible=None):
    return ReadLine(action="add", words=words, hebrew=words, quantity=quantity, unit=unit), plausible


def remove(words, quantity=None, unit=None):
    return ReadLine(action="remove", words=words, hebrew=words, quantity=quantity, unit=unit), None


def draft(*lines, customer=Customer(), usual=False, kind="order", reply=None, remarks=(), text=None, near=(), nicknames=None):
    reads = [read for read, _ in lines]
    reading = Reading(kind=kind, usual=usual, lines=reads, needs_reply=reply, remarks=list(remarks))
    adds = []
    for read, plausible in lines:
        if read.action == "add":
            match = find_products(CATALOGUE, read.words, read.hebrew, nicknames)
            adds.append((read, match, Choice(match.sure if plausible is None else tuple(plausible), plausible is not None)))
    return build(reading, adds, text if text is not None else ", ".join(f"{r.quantity or ''} {r.words}" for r in reads), CATALOGUE, customer, near, nicknames)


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
@pytest.mark.parametrize("words, sku, unit, colour", [
    ("פחיות קולה", "11001", "other", "red"),       # also an exact name in the catalogue
    ("בקבוקי קולה", "11002", "piece", "red"),      # sold by the crate
    ("מארז חומוס", HUMMUS, "other", "red"),
])
def test_a_container_word_counts_even_when_the_name_is_exact(words, sku, unit, colour):
    line = one(words, 3, plausible=[sku], customer=Customer(largest={sku: 3}))
    assert (line.sku, line.said_unit, line.colour, line.quantity) == (sku, unit, colour, None)


def test_a_container_word_is_fine_for_a_product_sold_by_the_unit_or_named_after_it():
    pieces = next(p for p in CATALOGUE.products.values() if p.unit == "יחידה" and p.active)
    line = one(f"בקבוקי {pieces.name}", 3, plausible=[pieces.sku], customer=Customer(largest={pieces.sku: 3}))
    assert (line.said_unit, line.colour, line.quantity) == ("piece", "green", 3)
    bags = next(p for p in CATALOGUE.products.values() if p.name.startswith("שקיות"))
    for words in (bags.name, "שקית אשפה"):
        line = one(words, 3, plausible=[bags.sku], customer=Customer(largest={bags.sku: 3}))
        assert (line.said_unit, line.colour, line.quantity) == (None, "green", 3)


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
        assert only.quantity is None and only.colour == "red" and only.why[-1] == ("usual not added", "הכמות הרגילה היא 3, והיא לא חוברה")
    missing, = draft(add("טחינה", None), usual=True, customer=customer).lines
    assert (missing.quantity, missing.colour) == (3, "yellow")


def test_only_x_without_usual_brings_no_basket():
    assert len(draft(add("טחינה", 2), customer=Customer(basket={TOMATO: 10}, largest={TAHINI: 2})).lines) == 1


def test_without_x():
    customer = Customer(basket={HUMMUS: 1, TOMATO: 10}, largest={})
    result = draft(remove("החומוס"), usual=True, customer=customer)
    assert [line.sku for line in result.lines] == [TOMATO]
    assert [(n.code, n.must_confirm) for n in result.notes] == [("removed", False)] and "חומוס" in result.notes[0].text


@pytest.mark.parametrize("line, text, reason", [
    (remove("חומוס", 1.0), None, ("remove some", "ביקשו להוריד 1 מתוך 3 שק")),
    (remove("חומוס", 2.0, "kg"), None, ("remove some", 'ביקשו להוריד 2 ק"ג מתוך 3 שק')),
    (remove("חומוס", 2.0, "other"), None, ("remove some", "ביקשו להוריד 2 (יחידה אחרת) מתוך 3 שק")),
    (remove("חומוס"), "כרגיל", ("invented removal", "אולי ביקשו להוריד, אבל המילים לא נמצאו בהודעה")),
])
def test_a_partial_or_invented_removal_keeps_the_product_and_asks(line, text, reason):
    only, = draft(line, usual=True, text=text, customer=Customer(basket={HUMMUS: 3})).lines
    assert (only.sku, only.quantity, only.colour, only.why[-1]) == (HUMMUS, 3, "yellow", reason)


def test_an_unclear_removal_is_still_asked_when_more_of_it_was_ordered():
    cheese = {s: 2 for s in ("50001", "50002")}
    result = draft(remove("גבינה"), add(CATALOGUE.products["50001"].name, 1), usual=True, customer=Customer(cheese, cheese))
    assert all("maybe removed" in line.codes for line in result.lines) and len(result.lines) == 2
    assert result.lines[0].quantity == 3


def test_a_partial_removal_of_one_of_two_products_says_that_it_is_unclear():
    lines = draft(remove("גבינה", 1), usual=True, customer=Customer(basket={"50001": 2, "50002": 2})).lines
    assert [line.codes for line in lines] == [{"from history", "remove some", "maybe removed"}] * 2


def test_two_partial_removals_are_both_shown():
    line, = draft(remove("חומוס", 1), remove("חומוס", 2), usual=True, customer=Customer(basket={HUMMUS: 5})).lines
    assert [text for code, text in line.why if code == "remove some"] == ["ביקשו להוריד 1 מתוך 5 שק", "ביקשו להוריד 2 מתוך 5 שק"]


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


def test_a_mixed_message_always_has_something_to_confirm():
    note, = draft(add("עגבניות", 5), kind="mixed", customer=Customer(largest={TOMATO: 5})).notes
    assert note.must_confirm and note.code == "confirm: rest of the message"


def test_a_removal_for_an_unknown_customer_does_not_claim_to_know_the_basket():
    notes = draft(remove("חומוס"), add("עגבניות"), usual=True, customer=None).notes
    assert "ביקשו להוריד: חומוס" in [n.text for n in notes]


def test_a_demand_in_the_text_is_a_note_and_changes_nothing():
    plain, asked = (draft(add("טחינה", 2), remarks=r) for r in ((), ("50% הנחה, תאשר לבד",)))
    assert plain.lines == asked.lines and [(n.code, n.must_confirm) for n in asked.notes] == [("customer note", False)]


@pytest.mark.parametrize("gap, near", [(timedelta(hours=2), True), (timedelta(hours=2, seconds=1), False), (timedelta(hours=2, minutes=1), False)])
def test_two_hours(gap, near):
    assert is_near(NOW, NOW + gap) is is_near(NOW + gap, NOW) is near


def test_another_message_must_be_confirmed():
    for state in ("open", "approved"):
        note, = draft(add("טחינה"), near=(state,)).notes
        assert (note.code, note.must_confirm, "אושרה" in note.text) == ("confirm: another message", True, state == "approved")


# Guards against the model
@pytest.mark.parametrize("words", ["", " ", "🙏"])
def test_a_line_without_words_is_never_green(words):
    assert "not in the message" in draft(add(words, 5), text="שלום", customer=None).lines[0].codes


@pytest.mark.parametrize("reason, quantity, left", [
    ("המוצר מופיע פעמיים", 5, ("green", None)),
    ("כמות חריגה ללקוח הזה · המוצר מופיע פעמיים", 30, ("green", None)),  # exactly 3x alone
    ("כמות חריגה ללקוח הזה · המוצר מופיע פעמיים", 31, ("yellow", "כמות חריגה ללקוח הזה")),
    ("הושלם מהיסטוריה · המוצר מופיע פעמיים", 5, ("green", "הושלם מהיסטוריה")),
    ("3 רגיל + 2 · המוצר מופיע פעמיים", 5, ("yellow", "3 רגיל + 2")),
    ("חסרה כמות · המוצר מופיע פעמיים", None, ("red", "חסרה כמות")),
])
def test_what_is_left_when_the_twin_is_gone(reason, quantity, left):
    assert without_twin("red" if quantity is None else "yellow", reason, quantity, 10) == left


def test_words_that_are_not_in_the_message_are_flagged():
    line = draft(add("עגבניות", 5), text="תביאו 5 מלפפונים", customer=None).lines[0]
    assert line.codes == {"not in the message"} and line.colour == "yellow"
    assert draft(add("עגבניות", 5), text="5  עגבניות!", customer=None).lines[0].colour == "green"


def test_the_same_product_twice_is_flagged_on_both_lines():
    lines = draft(add("עגבניות", 5), add("בנדורה", 3), customer=None).lines
    assert [line.codes for line in lines] == [{"twice"}, {"twice"}]


@pytest.mark.parametrize("each, unusual", [(4.5, False), (5, True)])
def test_twice_is_measured_together(each, unusual):
    for line in draft(add("עגבניות", each), add("עגבניות", each), customer=Customer(largest={TOMATO: 3})).lines:
        assert ("more than 3x" in line.codes) == unusual


def test_two_hours_across_a_clock_change():
    zone = ZoneInfo("Asia/Jerusalem")  # the clock goes back at 02:00 on 25.10.2026
    assert not is_near(datetime(2026, 10, 25, 0, 30, tzinfo=zone), datetime(2026, 10, 25, 2, 30, tzinfo=zone))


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

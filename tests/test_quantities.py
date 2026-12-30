"""R-22: a quantity that is not in the message is flagged."""
import re
import time

import pytest

from app.config import ROOT
from app.db import connect
from app.matcher import Match, normal
from app.chooser import Choice
from app.quantities import NUMBER_WORDS, PAIRS, UNIT_WORDS, numbers, split
from app.reader import Reading, ReadLine
from app.rules import build
from app.units import UNITS
from evals.draft import saved_drafts
from evals.run import latest, load
from evals.sample_db import sample_catalogue
from tests.test_api import ORIGIN, filled, handle, send, signed_in  # noqa: F401 (fixture)

MARK = "quantity not in the message"
TEXT = "הכמות לא נמצאה בהודעה"
CATALOGUE = sample_catalogue()


def marks(text, *lines, **reading):
    """lines: (words, quantity, unit) or (words, quantity, unit, "remove"). For each "add" line: is it marked?"""
    reads = [ReadLine(action=(*line, "add")[3], words=line[0], hebrew=line[0], quantity=line[1], unit=line[2]) for line in lines]
    reading = Reading(**{"kind": "order", "usual": False, "needs_reply": None, "remarks": [], **reading}, lines=reads)
    draft = build(reading, [(r, Match(), Choice((), False)) for r in reads if r.action == "add"], text, CATALOGUE, None)
    return [MARK in line.codes for line in draft.lines]


def readings(text):
    return [run[0][0] for run in numbers(split(text))]


def test_the_number_words_are_the_ones_in_the_business_rules():
    text = (ROOT / "qa" / "business-rules.md").read_text(encoding="utf-8")
    section = text[text.index("## Number words"):text.index("**Put together,**")]
    rows = dict(re.findall(r"^\| ([^|]+) \| ([^|]+) \|$", section, re.M))
    pairs = rows.pop("Two of a unit, in one word")
    assert pairs.split(". Not ")[0] == PAIRS
    assert {float(n): words for n, words in rows.items() if n not in ("Number", "---")} == NUMBER_WORDS


def test_every_unit_word_of_the_business_rules_can_carry_a_half():
    assert {normal(w) for name, others in UNITS.values() for w in (name, *others)} <= UNIT_WORDS


@pytest.mark.parametrize("value, words", [(v, w) for v, words in [*NUMBER_WORDS.items(), (2, PAIRS)] for w in words.split(", ")])
def test_every_word_is_read_as_its_number(value, words):
    assert readings(f"{words} xyz") == [value]


@pytest.mark.parametrize("text, expected", [
    ("שתים עשרה", [12]), ("שנים עשר", [12]), ("אחת עשרה", [11]), ("ותשע עשרה פיתות", [19]), ("לפני שנים", []),
    ("עשרים וחמישה", [25]), ("двадцать пять", [25]), ("خمسة وعشرين", [25]),
    ("מאה וחמישים", [150]), ("сто пятьдесят", [150]), ("مية وخمسين", [150]), ("מאה עשרים וחמישה", [125]), ("מאה ושתים עשרה", [112]),
    ("2 וחצי", [2.5]), ("שתיים וחצי", [2.5]), ("2 קילו וחצי", [2.5]), ("اتنين ونص", [2.5]), ("два с половиной", [2.5]),
    ("קילו וחצי", [1.5]), ("كيلو ونص", [1.5]), ("ארגז וחצי", [1.5]), ('ק"ג וחצי', [1.5]), ("3 ארגזים וחצי", [3.5]),
    ("2.5", [2.5]), ("2,5", [2.5]), ("1/2", [0.5]), ("½", [0.5]), ("1,000", [1000]), ("٣", [3]), ("5, 3", [5, 3]), ("3ארגזים", [3]),
    ("בשתי שקיות", [2]), ("לשלושה", [3]), ("5%", []), ("5 %", []), ("20 אחוז", []), ("5٪", []), ("5 процентов", []), ("%5", []), ("5% 3", [3]),
    ("① ❶ 5 מ²", [5]), ("5️⃣", [5]), ("דליים פחיים", []), ("עגבניות", [])])
def test_how_numbers_are_put_together(text, expected):
    assert readings(text) == expected


@pytest.mark.parametrize("text, lines, expected", [
    ("5 בצל", [("בצל", 5, None)], [False]),
    ("5 בצל", [("בצל", 50, None)], [True]),
    ("חמישה בצל", [("בצל", 5, None)], [False]),
    ("בצל", [("בצל", None, None)], [False]),                                                         # R-05 asks about it
    ("5 בצל וגזר", [("בצל", 5, None), ("גזר", 5, None)], [True, True]),                               # one number, one line
    ("5 בצל, 5 גזר", [("בצל", 5, None), ("גזר", 5, None)], [False, False]),
    ("3 קולה 1.5 ליטר", [("קולה 1.5 ליטר", 3, None)], [False]),                                       # a number in the product
    ("3 קולה 1.5 ליטר", [("קולה 1.5 ליטר", 1.5, None)], [True]),
    ("והקולה 1.5 ליטר", [("קולה 1.5 ליטר", 1.5, None)], [True]),
    ("3 גבינה 5%", [("גבינה", 5, None)], [True]),
    ("3 كرتونة مية", [("مية", 3, "crate")], [False]),
    ("תפוחים, ארגז", [("תפוחים", 1, "crate")], [False]),                                              # 1 without a number
    ("תפוחים", [("תפוחים", 1, None)], [True]),
    ("5 בצל וארגז תפוחים", [("בצל", 50, None), ("תפוחים", 1, "crate")], [True, True]),                 # the 5 is left over
    ("5 בצל וארגז תפוחים", [("בצל", 5, None), ("תפוחים", 1, "crate")], [False, False]),
    ("תה, ארגז אחד", [("תה", 1, "crate")], [False]),
    ("1 עגבניות וארגז מלפפון", [("עגבניות", 1, None), ("מלפפון", 1, "crate")], [False, False]),
    ("עגבניות, ארגז מלפפון", [("עגבניות", 1, None), ("מלפפון", 1, "crate")], [True, False]),
    ("2 טחינה, לא, 3, וארגז מלפפון", [("טחינה", 3, None), ("מלפפון", 1, "crate")], [False, True]),
    ("קילו וחצי שום", [("שום", 1.5, "kg")], [False]),
    ("קילו וחצי שום", [("שום", 0.5, "kg")], [True]),
    ("קילו וחצי שום", [("שום", 1, "kg")], [True]),
    ("كيلو ونص ثوم", [("ثوم", 0.5, "kg")], [True]),
    ("كيلو ونص ثوم", [("ثوم", 1.5, "kg")], [False]),
    ("עגבניות קילו וחצי קילו שום", [("עגבניות", 1, "kg"), ("שום", 0.5, "kg")], [False, False]),
    ("2 וחצי קילו שום", [("שום", 2.5, "kg")], [False]),
    ("2 וחצי קילו שום", [("שום", 2, "kg")], [True]),
    ("2 וחצי קילו שום", [("שום", 0.5, "kg")], [True]),
    ("עגבניות 2 וחצי קילו שום", [("עגבניות", 2, None), ("שום", 0.5, "kg")], [False, False]),
    ("בצל עשרים, ושלוש גזר", [("בצל", 20, None), ("גזר", 3, None)], [False, False]),
    ("בצל עשרים, ושלוש גזר", [("בצל", 20, None), ("גזר", 4, None)], [True, True]),
    ("בצל עשרים ושלוש גזר, 23 פיתות", [("בצל", 20, None), ("גזר", 3, None), ("פיתות", 23, None)], [False, False, False]),
    ("וקולה 2 וחצי קילו שום", [("קולה 2", None, None), ("שום", 0.5, "kg")], [False, False]),
    ("בלי קולה 2, בצל", [("קולה 2", None, None, "remove"), ("בצל", 2, None)], [True]),
    ("שקיים טחינה", [("טחינה", 2, "sack")], [False]),
])
def test_which_lines_are_marked(text, lines, expected):
    assert marks(text, *lines) == expected


def test_a_number_left_over_keeps_the_joined_reading():
    """Written in the rule as rare and safe: two lines that were right are checked once more."""
    assert marks("2 טחינה, לא, 3, בצל עשרים ושלוש גזר", ("טחינה", 3, None), ("בצל", 20, None), ("גזר", 3, None)) == [True, True, True]


def test_a_number_to_take_off_is_used_up_by_its_own_line():
    lines = [("בצל", 2, "sack"), ("גזר", 2, "sack", "remove")]
    assert marks("בצל, תוריד 2 שק גזר", *lines) == [True]
    assert marks("2 בצל, תוריד 2 שק גזר", *lines) == [False]
    assert marks("ארגז בצל, תוריד 2 שק גזר", ("בצל", 1, "crate"), lines[1]) == [False]


def test_a_number_in_a_remark_or_a_question_is_not_a_quantity():
    line = ("בצל", 5, None)
    assert marks("בצל. עד 5 בבוקר", line, remarks=["עד 5 בבוקר"]) == [True]
    assert marks("בצל. אפשר עד 5?", line, kind="mixed", needs_reply="אפשר עד 5?") == [True]
    assert marks("5 בצל. אפשר עד 5?", line, kind="mixed", needs_reply="אפשר עד 5?", remarks=["אפשר עד 5?"]) == [False]  # counted once
    assert marks("בצל, עד השעה 5", line, remarks=["להביא עד 5"]) == [True]  # the model wrote the remark in its own words


def test_what_the_rule_does_not_catch():
    """Listed in R-22. If this fails, the rule text has to change too."""
    assert marks("3 עגבניות 5 מלפפון", ("עגבניות", 5, None), ("מלפפון", 3, None)) == [False, False]
    assert marks("2 טחינה, לא, 3", ("טחינה", 2, None)) == [False]
    assert marks("עגבניות עד שעה 8", ("עגבניות", 8, None)) == [False]


def test_a_line_from_the_basket_and_a_sum_are_not_marked():
    drafts = saved_drafts()
    assert not [(x, line.words) for x, d in drafts.items() for line in d.lines if MARK in line.codes]
    lines = {line.codes >= {"usual plus"} for line in drafts["m02"].lines}
    assert True in lines  # 3 + 2: the 2 is looked for, not the 5


def test_planted_mistakes_in_the_sample_messages_are_marked():
    """Every quantity of the saved readings, changed to a number that is nowhere in the message."""
    answers = {a["id"]: Reading(**a["answer"]) for a in latest("reader")["answers"]}
    planted = missed = 0
    for message in load("data/messages.json"):
        reading = answers[message["id"]]
        lines = [(r.words, r.quantity, r.unit, r.action) for r in reading.lines]
        rest = {"kind": "order", "remarks": reading.remarks, "needs_reply": reading.needs_reply}
        for i, line in enumerate(lines):
            if line[1] is None or line[3] != "add":
                continue
            adds = sum(other[3] == "add" for other in lines[:i])
            for wrong in (line[1] * 10 + 7, line[1] + 113):
                changed = [*lines[:i], (line[0], wrong, line[2], "add"), *lines[i + 1:]]
                planted += 1
                missed += not marks(message["text"], *changed, **rest)[adds]
    assert planted > 150 and missed == 0


@pytest.mark.parametrize("form", ["{} ו{}", "מאה {} ו{} וחצי"])
def test_a_long_message_of_joined_numbers_is_read_quickly(form):
    tens, ones = "עשרים שלושים ארבעים חמישים שישים שבעים שמונים תשעים", "אחת שתיים שלוש ארבע חמש שש שבע"
    words = [form.format(t, o) for t in tens.split() for o in ones.split()]
    values = [n / 2 for n in range(1, 400)]
    start = time.perf_counter()
    marks(" בצל ".join(words)[:2000], *((f"מוצר{i}", v, None) for i, v in enumerate(values)))
    assert time.perf_counter() - start < 5


@pytest.fixture
def post(signed_in, settings):  # noqa: F811
    """The customer wrote 5 and the model read 50: one line, marked."""
    new = send(signed_in, text="5 עגבניות").json()["id"]
    handle(settings, ("עגבניות", 50))

    def send_change(action="", **body):
        draft = send_change.draft()
        return signed_in.post(f"/api/drafts/{draft['id']}/lines/{draft['lines'][0]['id']}{action}", json={"version": draft["version"], **body}, headers=ORIGIN)

    send_change.draft = lambda: signed_in.get(f"/api/messages/{new}").json()["draft"]
    send_change.line = lambda: send_change.draft()["lines"][0]
    send_change.approve = lambda: signed_in.post(f"/api/drafts/{send_change.draft()['id']}/approve", json={"version": send_change.draft()["version"]}, headers=ORIGIN)
    return send_change


def marked(line):
    return TEXT in (line["reason"] or "").split(" · ")


def test_the_mark_blocks_approval_until_she_confirms(post):
    assert marked(post.line()) and post.line()["colour"] == "yellow"
    assert post.approve().status_code == 422
    assert post("/confirm").status_code == 200
    assert post.approve().status_code == 200


def test_another_quantity_answers_the_mark_and_the_same_one_does_not(post):
    assert post(quantity=50).status_code == 200
    assert marked(post.line()) and post.approve().status_code == 422
    assert post(sku="60001", quantity=5).status_code == 200
    assert not marked(post.line())


@pytest.mark.parametrize("body", [{"sku": "60002"}, {"sku": "60002", "quantity": 50}])  # a suggestion; the form with only the product changed
def test_changing_only_the_product_keeps_the_mark_also_after_a_confirmation(post, body):
    assert post(**body).status_code == 200 and marked(post.line())
    post("/confirm")
    assert post(sku="60001").status_code == 200
    assert marked(post.line()) and not post.line()["confirmed"]


def test_a_misread_quantity_does_not_come_back_with_another_product(post):
    assert post(quantity=5).status_code == 200
    assert post(sku="60002").status_code == 200
    assert (post.line()["quantity"], post.line()["colour"]) != (50, "green") and post.line()["quantity"] != 50


def test_a_red_line_shows_both_reasons_and_a_typed_quantity_clears_both(post, settings):  # noqa: F811
    draft = build(Reading(kind="order", usual=False, needs_reply=None, remarks=[], lines=[
        ReadLine(action="add", words="עגבניות", hebrew="עגבניות", quantity=7, unit="sack")]),
        [(ReadLine(action="add", words="עגבניות", hebrew="עגבניות", quantity=7, unit="sack"), Match(("60001",)), Choice(("60001",), False))],
        "5 שקים עגבניות", CATALOGUE, None)
    assert draft.lines[0].codes == {"unit differs", MARK} and draft.lines[0].colour == "red"
    with connect(settings.db_path) as con:
        con.execute("UPDATE draft_lines SET quantity = NULL, colour = 'red', reason = ?", (f"היחידה שונה מהקטלוג · {TEXT}",))
    assert post(quantity=5).status_code == 200
    assert not marked(post.line()) and post.line()["colour"] != "red"

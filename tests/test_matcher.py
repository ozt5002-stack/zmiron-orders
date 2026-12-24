import json

import pytest

from app.config import ROOT
from app.db import connect
from app.matcher import (customers_by_phone, find_in_basket, find_products, load_catalogue,
                         load_nicknames, normal)
from evals.sample_db import build
from evals.score import score_candidates
from tests import test_sample_data as sample

EXPECTED = json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8"))
# What the reader gives for the Arabic and Russian words of the messages.
HEBREW = {
    "لبنة": "לבנה", "زعتر": "זעתר", "بصل": "בצל", "فلافل": "פלאפל", "طحينة": "טחינה", "كباب": "קבב", "بندورة": "עגבניות",
    "белой муки": "קמח לבן", "сахара": "סוכר", "яиц L": "ביצים L", "помидоров": "עגבניות", "филе амнона": "פילה אמנון",
    "лимонов": "לימונים"}


@pytest.fixture(scope="module")
def path(tmp_path_factory):
    return build(tmp_path_factory.mktemp("matcher"))


@pytest.fixture(scope="module")
def catalogue(path):
    with connect(path) as con:
        return load_catalogue(con)


def test_customers_for_a_phone(path):
    with connect(path) as con:
        codes = {r["id"]: r["priority_code"] for r in con.execute("SELECT id, priority_code FROM customers")}
        found = {p: [codes[i] for i in customers_by_phone(con, p)] for p in ("+972000000001", "+972000000003", "+972000000999")}
    assert found == {"+972000000001": ["C1001"], "+972000000003": ["C1003", "C1004"], "+972000000999": []}


def test_the_right_product_is_offered_for_nearly_every_expected_line(catalogue):
    answers = [{"id": x["id"], "answer": {"lines": [
        {"action": "add", "words": l["words"], "hebrew": HEBREW.get(l["words"], l["words"])} for l in x["lines"]]}} for x in EXPECTED]
    (good, total), misses = score_candidates(
        EXPECTED, answers, lambda g: find_products(catalogue, g["words"], g["hebrew"]).candidates)
    assert total >= 95 and good / total >= 0.95, misses


def test_the_score_sees_a_product_that_is_not_offered():
    x = next(x for x in EXPECTED if x["id"] == "m11")
    answer = [{"id": "m11", "answer": {"lines": [{"action": "add", "words": l["words"]} for l in x["lines"]]}}]
    assert score_candidates([x], answer, lambda g: [])[0] == [0, len(x["lines"])]
    assert score_candidates([x], [{"id": "m11", "answer": None}], lambda g: [])[0] == [0, len(x["lines"])]


@pytest.mark.parametrize("words", ["גבינה", "פיתות", "שמן", "קפה טחון", "שקיות אשפה", "קציצות בורגר", "a", "", "!!", "1.5"])
def test_never_more_than_eight_and_never_twice(catalogue, words):
    found = find_products(catalogue, words)
    assert len(found.candidates) <= 8 and len(set(found.candidates)) == len(found.candidates)
    assert set(found.sure) <= set(found.candidates) <= set(sample.CATALOG)


def test_an_exact_alias_of_one_product_is_sure(catalogue):
    assert find_products(catalogue, "בנדורה").sure == ("60001",)
    assert find_products(catalogue, " בצל   יבש. ").sure == ("60004",)


def test_a_shared_alias_is_not_exact(catalogue):
    assert set(find_products(catalogue, "פיתות").sure) == {"80001", "80002"}
    assert len(find_products(catalogue, "גבינה").sure) == 8


def test_similar_words_are_offered_and_never_sure(catalogue):
    found = find_products(catalogue, "כרוביט")
    assert found.sure == () and found.candidates[0] == "60016"


def test_the_hebrew_name_only_finds_candidates(catalogue):
    found = find_products(catalogue, "бандура", "בנדורה")
    assert found.sure == () and found.candidates[0] == "60001"


def test_a_product_that_does_not_exist_is_not_sure(catalogue):
    assert find_products(catalogue, "וואסאבי", "ווסאבי").candidates == ()
    assert find_products(catalogue, "פחם").sure == ()


def test_recently_bought_products_come_first_among_equals(catalogue):
    assert find_products(catalogue, "פיתות").candidates[0] == "80001"
    assert find_products(catalogue, "פיתות", bought={"80002"}).candidates[0] == "80002"
    assert find_products(catalogue, "קולא").candidates[0] == "11001"
    assert find_products(catalogue, "קולא", bought={"11002"}).candidates[0] == "11002"


def test_an_inactive_product_is_returned_and_marked(catalogue):
    assert find_products(catalogue, "ריקוטה").sure == ("50020",)
    assert catalogue.products["50020"].active is False and catalogue.products["60001"].active is True


def test_a_nickname_is_exact_for_its_customer_only_and_never_inactive(path, catalogue):
    with connect(path, write=True) as con:
        a, b = (con.execute("SELECT id FROM customers WHERE priority_code = ?", (c,)).fetchone()[0] for c in ("C1001", "C1002"))
        con.executemany("INSERT INTO nicknames VALUES (?, ?, ?, ?, ?)", [
            (a, "הלבן", "50003", "דנה", "2026-12-01T10:00:00Z"), (a, "הרגילה", "50020", "דנה", "2026-12-01T10:00:00Z"),
            (a, "פיתות", "80002", "דנה", "2026-12-01T10:00:00Z"), (b, "הצהוב", "50002", "דנה", "2026-12-01T10:00:00Z")])
    with connect(path) as con:
        mine, others = load_nicknames(con, a), load_nicknames(con, b)
    found = find_products(catalogue, "הלבן", nicknames=mine)
    assert found.sure == ("50003",) and found.from_nickname
    assert find_products(catalogue, "פיתות", nicknames=mine).sure == ("80002",)
    assert find_products(catalogue, "הלבן", nicknames=others).sure == ()
    assert set(mine) == {normal("הלבן"), normal("פיתות")} and set(others) == {normal("הצהוב")}


@pytest.mark.parametrize("x", [x for x in EXPECTED if x["remove"]], ids=lambda x: x["id"])
def test_removed_products_of_the_answer_key(catalogue, x):
    basket = set(sample.usual_basket(x["customer"] or x["then_choose"]))
    for item in x["remove"]:
        found = find_in_basket(catalogue, item["words"], None, basket)
        want = {"removed": {item["sku"]}, "not_in_basket": set(), "several": set(item.get("candidates", []))}[item["result"]]
        assert set(found.skus) == want and found.sure


def test_remove_looks_only_in_the_basket(catalogue):
    assert find_in_basket(catalogue, "גבינה", None, {"50001", "60001"}).skus == ("50001",)
    assert find_in_basket(catalogue, "פיתות", None, {"60001"}).skus == ()
    assert find_in_basket(catalogue, "помидоры", "עגבניות", {"60001", "50001"}).skus == ("60001",)


def test_a_similar_word_to_remove_is_not_sure(catalogue):
    found = find_in_basket(catalogue, "חומס", None, {"20001", "60001"})
    assert found.skus == ("20001",) and not found.sure
    assert find_in_basket(catalogue, "תפוחי אדמה", None, {"60001", "20001"}).skus == ()
    assert find_in_basket(catalogue, "קוטאג", None, {"70005", "60017"}).skus == ()


@pytest.mark.parametrize("words, basket, skus, sure", [
    ("שמן", {"40003", "60001"}, ("40003",), False),   # only the frying oil is in the basket
    ("בצל", {"60005", "60001"}, ("60005",), False),   # only the red onion
    ("קמח", {"30002"}, ("30002",), False),
    ("בצל", {"60004", "60005"}, ("60004", "60005"), False),
    ("בצל", {"60004", "60001"}, ("60004",), True),
    ("בצל סגול", {"60004", "60005"}, ("60005",), True),
    ("טחינה", {"60004"}, (), True),
    ("לחמניה", {"80004"}, ("80004",), False),
    ("לחמנייה", {"80004"}, ("80004",), False),
])
def test_remove_does_not_miss_a_relative_in_the_basket(catalogue, words, basket, skus, sure):
    found = find_in_basket(catalogue, words, words, basket)
    assert (found.skus, found.sure) == (skus, sure)


def test_remove_knows_the_nicknames_of_the_customer(catalogue):
    mine = {normal("בצל"): "60005"}
    assert find_in_basket(catalogue, "הבצל", None, {"60004", "60005"}, mine).skus == ("60005",)
    assert find_in_basket(catalogue, "בצל", None, {"60004"}, mine).skus == ()


def test_the_hebrew_name_does_not_overrule_known_words(catalogue):
    assert find_in_basket(catalogue, "לבנה", "גבינה לבנה", {"50003"}).sure is False
    assert find_in_basket(catalogue, "לבנה", "גבינה לבנה", {"50003", "50009"}).sure is False


def test_a_sure_product_still_comes_with_its_relatives(catalogue):
    found = find_products(catalogue, "בצל")
    assert found.sure == ("60004",) and found.candidates[0] == "60004" and "60005" in found.candidates


def test_a_plural_finds_the_whole_kind(catalogue):
    assert set(find_products(catalogue, "גבינות").candidates) >= {"50001", "50002", "50003"}


@pytest.mark.parametrize("a, b", [("קוטג'", "קוטג"), ('ק"ג', "קג"), ("  Eggs, L ", "eggs l"), ("לחם", "לחמ"), ("קמח־מלא", "קמח מלא")])
def test_marks_case_and_final_letters_do_not_matter(a, b):
    assert normal(a) == normal(b)

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import corrections
from app.db import connect
from app.worker import process_next
from tests.test_api import ORIGIN, FakeLlm, filled, handle, send, signed_in  # noqa: F401 (fixture)

WORDS = "עגבניות"


@pytest.fixture
def post(signed_in, settings):  # noqa: F811
    """A draft for customer 1: a green line, a red line and a note; `post` sends a change with the current version."""
    new = send(signed_in).json()["id"]
    handle(settings, (WORDS, 5), ("xyz", None), kind="mixed", needs_reply="ומתי מגיע?")

    def send_change(path, version=None, **body):
        now = send_change.see()["draft"]
        return signed_in.post(path.format(d=now["id"]), json={"version": now["version"] if version is None else version, **body}, headers=ORIGIN)

    send_change.see = lambda: signed_in.get(f"/api/messages/{new}").json()
    send_change.lines = lambda: send_change.see()["draft"]["lines"]
    send_change.message, send_change.client, send_change.db = new, signed_in, settings.db_path
    return send_change


def path(line, action=""):
    return "/api/drafts/{d}/lines/" + str(line["id"]) + action


def log(db):
    with connect(db) as con:
        return [dict(r) for r in con.execute("SELECT clerk, action, before, after FROM audit_log WHERE action != 'new message' ORDER BY id")]


def bought(db, unit='ק"ג'):
    """Products that customer 1 ordered lately, sold by this unit; not the one that is in the draft."""
    with connect(db) as con:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT p.sku FROM past_order_lines l JOIN past_orders o ON o.id = l.order_id JOIN products p ON p.sku = l.sku"
            " WHERE o.customer_id = 1 AND p.unit = ? AND p.active = 1 AND p.sku != '60001' AND o.ordered_at >= '2026-10-01' ORDER BY p.sku", (unit,))]


def test_choosing_a_product_and_a_quantity(post):
    red = post.lines()[1]
    sku = bought(post.db)[0]
    assert post(path(red), sku=sku, quantity=3).status_code == 200
    line = post.lines()[1]
    assert (line["product"]["sku"], line["quantity"], line["colour"], line["words"]) == (sku, 3, "green", "xyz")
    entry, = log(post.db)
    assert entry["clerk"] == "דנה" and entry["action"] == "change line"
    assert json.loads(entry["before"])["sku"] is None and json.loads(entry["after"])["quantity"] == 3
    assert post.see()["draft"]["version"] == 2


def test_a_product_alone_keeps_the_said_quantity_only_when_the_unit_fits(post):
    red = post.lines()[1]
    for quantity, unit, expected, colour in ((4, None, 4, "yellow"), (4, "sack", None, "red"), (None, None, None, "red"), (0.25, None, None, "red")):
        with connect(post.db) as con:
            con.execute("UPDATE draft_lines SET sku = NULL, said_quantity = ?, said_unit = ? WHERE id = ?", (quantity, unit, red["id"]))
        assert post(path(red), sku="60002").status_code == 200
        line = post.lines()[1]
        assert (line["quantity"], line["colour"]) == (expected, colour)


@pytest.mark.parametrize("sku, quantity, status", [
    ("60002", 0, 422), ("60002", -1, 422), ("60002", 0.5, 200), ("60002", 0.25, 422), ("60002", 1, 200),
    ("10001", 1, 200), ("10001", 0.5, 422), ("10001", 1.5, 422), ("99999", 1, 422)])
def test_quantity_limits(post, sku, quantity, status):
    assert post(path(post.lines()[1]), sku=sku, quantity=quantity).status_code == status
    assert post("/api/drafts/{d}/lines", sku=sku, quantity=quantity).status_code == status


def test_an_inactive_product_cannot_be_chosen(post):
    with connect(post.db) as con:
        sku = con.execute("SELECT sku FROM products WHERE active = 0").fetchone()[0]
    r = post(path(post.lines()[1]), sku=sku, quantity=1)
    assert r.status_code == 422 and r.json() == {"error": "המוצר לא פעיל"}
    assert sku not in [p["sku"] for p in post.client.get("/api/choices").json()["products"]]


def test_a_quantity_that_the_customer_did_not_say_never_moves_to_another_product(post):
    line = post.lines()[0]  # she typed 7, the customer wrote 5
    post(path(line), quantity=7)
    post(path(line), sku="60002")
    assert post.lines()[0]["quantity"] == 5
    with connect(post.db) as con:  # a proposed usual quantity
        con.execute("UPDATE draft_lines SET quantity = 20, said_quantity = NULL WHERE id = ?", (line["id"],))
    post(path(line), sku="10001")
    assert (post.lines()[0]["quantity"], post.lines()[0]["colour"]) == (None, "red")


def test_a_product_that_is_new_to_the_customer_is_asked_again_after_every_change(post):
    line = post.lines()[0]
    for change in ({"sku": "60002", "quantity": 2}, {"quantity": 90000}):
        assert post(path(line), **change).status_code == 200
        assert post.lines()[0]["colour"] == "yellow" and "חדש" in post.lines()[0]["reason"]


def test_an_unusual_quantity_is_asked_once_more(post):
    with connect(post.db) as con:
        largest = con.execute("SELECT max(l.quantity) FROM past_order_lines l JOIN past_orders o ON o.id = l.order_id"
                              " WHERE o.customer_id = 1 AND l.sku = '60001'").fetchone()[0]
    line = post.lines()[0]
    post(path(line), quantity=largest * 3)
    assert post.lines()[0]["colour"] == "green"
    post(path(line), quantity=largest * 3 + 1)
    assert post.lines()[0]["colour"] == "yellow" and "כמות חריגה" in post.lines()[0]["reason"]
    assert post(path(line, "/confirm")).status_code == 200
    assert post.lines()[0]["confirmed"] == 1
    post(path(line), quantity=largest * 3 + 2)
    assert post.lines()[0]["confirmed"] == 0  # another quantity is another question


def test_a_product_that_is_already_there_is_flagged(post):
    post(path(post.lines()[1]), sku="60001", quantity=1)
    assert "פעמיים" in post.lines()[1]["reason"] and post.lines()[1]["colour"] == "yellow"
    post("/api/drafts/{d}/lines", sku="60001", quantity=1)
    assert post.lines()[2]["colour"] == "yellow"
    post(path(post.lines()[1]), quantity=2)  # another quantity does not answer the question
    assert "פעמיים" in post.lines()[1]["reason"]


@pytest.mark.parametrize("change", ["remove", "other product"])
def test_a_line_whose_twin_is_gone_is_judged_alone(post, change):
    other = bought(post.db)[0]
    post(path(post.lines()[1], "/remove"))
    post("/api/drafts/{d}/lines", sku="60001", quantity=1)
    post("/api/drafts/{d}/lines", sku="60001", quantity=2)
    first, _, last = post.lines()
    assert last["colour"] == "yellow"
    for line in (first, post.lines()[1]):
        post(path(line, "/remove")) if change == "remove" else post(path(line), sku=other, quantity=1)
    line = next(x for x in post.lines() if x["id"] == last["id"])
    assert (line["colour"], line["reason"]) == ("green", None)


def test_a_line_whose_twin_is_gone_keeps_its_other_questions(post):
    with connect(post.db) as con:
        never = con.execute("SELECT sku FROM products p WHERE active = 1 AND NOT EXISTS (SELECT 1 FROM past_order_lines l"
                            " JOIN past_orders o ON o.id = l.order_id WHERE o.customer_id = 1 AND l.sku = p.sku)").fetchone()[0]
    for _ in range(2):
        post("/api/drafts/{d}/lines", sku=never, quantity=1)
    assert "פעמיים" in post.lines()[3]["reason"]
    post(path(post.lines()[2], "/remove"))
    assert (post.lines()[2]["colour"], post.lines()[2]["reason"]) == ("yellow", "מוצר חדש ללקוח הזה")


def test_two_lines_of_one_product_are_unusual_together(post):
    with connect(post.db) as con:
        largest = con.execute("SELECT max(l.quantity) FROM past_order_lines l JOIN past_orders o ON o.id = l.order_id"
                              " WHERE o.customer_id = 1 AND l.sku = '60001'").fetchone()[0]
    post(path(post.lines()[0]), quantity=largest * 2)
    post(path(post.lines()[1]), sku="60001", quantity=largest * 2)
    assert "כמות חריגה" in post.lines()[1]["reason"]


def test_add_and_remove(post):
    assert post("/api/drafts/{d}/lines", sku="10001", quantity=2).status_code == 200
    added = post.lines()[-1]
    assert (added["product"]["sku"], added["quantity"], added["origin"], added["colour"]) == ("10001", 2, "clerk", "yellow")
    assert post(path(added, "/remove")).status_code == 200
    assert len(post.lines()) == 2 and post(path(added, "/remove")).status_code == 404
    assert [e["action"] for e in log(post.db)] == ["add line", "remove line"]


def test_only_a_yellow_line_can_be_confirmed(post):
    green, red = post.lines()
    assert post(path(red, "/confirm")).status_code == post(path(green, "/confirm")).status_code == 422
    assert not any(line["confirmed"] for line in post.lines())


def test_a_quantity_without_a_product_is_refused(post):
    assert post(path(post.lines()[1]), quantity=3).json() == {"error": "קודם בוחרים מוצר"}


def test_confirming_a_note(post):
    note, = post.see()["draft"]["notes"]
    assert post("/api/drafts/{d}/notes/" + str(note["id"]) + "/confirm").status_code == 200
    assert post.see()["draft"]["notes"][0]["confirmed"] == 1
    assert post("/api/drafts/{d}/notes/999/confirm").status_code == 404


def test_a_line_of_another_draft_is_not_reachable(post, settings):
    other = send(post.client).json()["id"]
    handle(settings, (WORDS, 1))
    line = post.client.get(f"/api/messages/{other}").json()["draft"]["lines"][0]
    for action in ("", "/remove", "/confirm"):
        assert post(path(line, action), **({"quantity": 2} if not action else {})).status_code == 404


def test_an_old_version_is_refused_and_changes_nothing(post):
    first, second = post.lines()
    assert post(path(first), quantity=1).status_code == 200
    before = post.see()
    for target, body in ((path(first), {"quantity": 2}), (path(first, "/remove"), {}), ("/api/drafts/{d}/lines", {"sku": "60002", "quantity": 1}),
                         (path(second, "/confirm"), {}), ("/api/drafts/{d}/notes/1/confirm", {}),
                         (f"/api/messages/{post.message}/customer", {"customer_id": 2})):
        assert post(target, version=1, **body).status_code == 409, target
    assert post.see() == before and len(log(post.db)) == 1


@pytest.mark.parametrize("draft, message", [("stale", "manual"), ("approved", "approved"), ("open", "processing")])
def test_a_closed_draft_cannot_be_changed(post, draft, message):
    line = post.lines()[0]
    with connect(post.db) as con:
        con.execute("UPDATE drafts SET status = ?", (draft,))
        con.execute("UPDATE messages SET status = ? WHERE id = ?", (message, post.message))
    for target, body in ((path(line), {"quantity": 2}), (path(line, "/remove"), {}), (path(line, "/confirm"), {}),
                         ("/api/drafts/{d}/lines", {"sku": "60002", "quantity": 1}), ("/api/drafts/{d}/notes/1/confirm", {})):
        assert post(target, **body).status_code == 409


def test_what_a_new_customer_discards_is_in_the_log(post):
    post("/api/drafts/{d}/lines", sku="10001", quantity=2)
    draft = post.see()["draft"]
    r = post.client.post(f"/api/messages/{post.message}/customer", json={"version": draft["version"], "customer_id": 2}, headers=ORIGIN)
    assert r.status_code == 200
    assert {"sku": "10001", "quantity": 2} in json.loads(log(post.db)[-1]["before"])["lines"]


def test_an_id_that_is_too_big_is_refused(post):
    assert post("/api/drafts/{d}/lines/" + "9" * 30, quantity=1).status_code == 422


def test_choosing_a_customer_computes_the_draft_again(post, settings):
    r = post(f"/api/messages/{post.message}/customer", customer_id=2)
    assert r.status_code == 200 and post.see()["status"] == "queued"
    assert post(f"/api/messages/{post.message}/customer", customer_id=3).status_code == 409  # being computed
    assert process_next(settings.db_path, FakeLlm(None)) == post.message  # the saved reading is used, not the model
    draft = post.see()["draft"]
    assert draft["customer"]["id"] == 2 and draft["version"] == 2 and draft["status"] == "open"
    assert json.loads(log(post.db)[0]["after"]) == {"message": post.message, "customer": 2}


def test_the_log_never_names_an_id_that_was_given_again(post, settings):
    note = post.see()["draft"]["notes"][0]["id"]
    lines = {line["id"] for line in post.lines()}
    assert post("/api/drafts/{d}/notes/" + str(note) + "/confirm").status_code == 200
    post(f"/api/messages/{post.message}/customer", customer_id=2)
    process_next(settings.db_path, FakeLlm(None))
    assert json.loads(log(post.db)[0]["after"]) == {"note": note, "about": "rest of the message"}
    assert note not in {n["id"] for n in post.see()["draft"]["notes"]} and not lines & {line["id"] for line in post.lines()}


def test_choosing_customers_has_an_hourly_limit(post, settings, monkeypatch):
    monkeypatch.setattr("app.api.CHOICES_PER_HOUR", 1)
    for status in (200, 429):
        assert post(f"/api/messages/{post.message}/customer", customer_id=2).status_code == status
        process_next(settings.db_path, FakeLlm(None))


def test_a_new_message_in_the_log_says_which_one(post):
    with connect(post.db) as con:
        entry = con.execute("SELECT after FROM audit_log WHERE action = 'new message'").fetchone()["after"]
        assert json.loads(entry) == {"message": con.execute("SELECT external_id FROM messages").fetchone()[0]}


def test_a_failed_computation_leaves_the_draft_read_only(post, settings, monkeypatch):
    line = post.lines()[0]
    post(f"/api/messages/{post.message}/customer", customer_id=2)
    monkeypatch.setattr("app.worker.build", lambda *a, **k: 1 / 0)
    process_next(settings.db_path, FakeLlm(None))
    assert post.see()["draft"]["status"] == "stale" and post.see()["status"] == "manual"
    assert post(path(line), quantity=2).status_code == 409
    monkeypatch.undo()
    assert post(f"/api/messages/{post.message}/customer", customer_id=1).status_code == 200  # she can try again


@pytest.mark.parametrize("status, customer, answer", [("approved", 2, 409), ("ready", 999, 422)])
def test_a_customer_is_refused(post, status, customer, answer):
    with connect(post.db) as con:
        con.execute("UPDATE messages SET status = ? WHERE id = ?", (status, post.message))
    assert post(f"/api/messages/{post.message}/customer", customer_id=customer).status_code == answer


def test_a_message_that_was_never_read_is_not_sent_to_the_model_by_choosing_a_customer(post):
    with connect(post.db) as con:
        con.execute("UPDATE messages SET status = 'manual', reader_json = NULL WHERE id = ?", (post.message,))
    assert post(f"/api/messages/{post.message}/customer", customer_id=2).status_code == 409


def test_the_log_never_holds_the_words_of_the_customer(post):
    note, = post.see()["draft"]["notes"]
    for line in post.lines():
        post(path(line), sku="60003", quantity=1)
    post("/api/drafts/{d}/notes/" + str(note["id"]) + "/confirm")
    post(path(post.lines()[0], "/remove"))
    text = json.dumps(log(post.db), ensure_ascii=False)
    assert len(log(post.db)) == 4 and not [w for w in ("xyz", WORDS, "ומתי") if w in text]


def test_two_changes_at_once_leave_one(post):
    line, draft = post.lines()[0], post.see()["draft"]

    def change(quantity):
        try:
            corrections.change_line(post.db, "דנה", draft["id"], draft["version"], line["id"], None, quantity)
            return 1
        except corrections.Refused:
            return 0

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(change, (1, 2, 3, 4))) == 1
    assert post.see()["draft"]["version"] == draft["version"] + 1


def nicknames(db):
    with connect(db) as con:
        return {(r["customer_id"], r["text"]): r["sku"] for r in con.execute("SELECT * FROM nicknames")}


def test_a_nickname_is_asked_for_and_saved_only_on_request(post, settings):
    line = post.lines()[1]
    assert post(path(line), sku="60001", quantity=3).json() == {"ask_to_remember": True}
    assert nicknames(post.db) == {}
    assert post(path(line), quantity=4).json() == {"ask_to_remember": False}  # the product did not change
    assert post(path(line, "/remember")).status_code == 200
    assert nicknames(post.db) == {(1, "xyz"): "60001"}
    assert "xyz" not in json.dumps(log(post.db))
    for phone, sku, colour in (("+972000000001", "60001", "green"), ("+972000000002", None, "red")):
        new = send(post.client, "3 xyz", phone).json()["id"]
        handle(settings, ("xyz", 3))
        got, = post.client.get(f"/api/messages/{new}").json()["draft"]["lines"]
        assert (got["sku"], got["colour"]) == (sku, colour)


def test_saving_a_nickname_again_replaces_it(post):
    for sku in ("60002", "60003"):
        post(path(post.lines()[1]), sku=sku, quantity=3)
        post(path(post.lines()[1], "/remember"))
    assert nicknames(post.db) == {(1, "xyz"): "60003"}


def test_a_nickname_to_an_inactive_product_is_ignored(post, settings):
    post(path(post.lines()[1]), sku="60002", quantity=3)
    post(path(post.lines()[1], "/remember"))
    with connect(post.db) as con:
        con.execute("UPDATE products SET active = 0 WHERE sku = '60002'")
    new = send(post.client, "3 xyz").json()["id"]
    handle(settings, ("xyz", 3))
    got, = post.client.get(f"/api/messages/{new}").json()["draft"]["lines"]
    assert got["sku"] is None and got["colour"] == "red"


def test_nothing_to_remember_without_a_customer_a_product_or_customer_words(post):
    assert post(path(post.lines()[1], "/remember")).status_code == 422
    post("/api/drafts/{d}/lines", sku="10001", quantity=2)
    assert post(path(post.lines()[-1], "/remember")).status_code == 422
    with connect(post.db) as con:
        con.execute("UPDATE drafts SET customer_id = NULL")
    assert post(path(post.lines()[0], "/remember")).status_code == 422
    assert post(path(post.lines()[1]), sku="60002", quantity=3).json() == {"ask_to_remember": False}


@pytest.mark.parametrize("tomato, cucumber_words, key", [("🍅", "🥒", ""), ("🍅 xyz", "🥒 xyz", "xyz")])
def test_words_with_a_picture_are_not_a_nickname(post, settings, tomato, cucumber_words, key):
    """The key has no pictures, so tomatoes would answer for cucumbers."""
    new = send(post.client, "5 " + tomato).json()["id"]
    handle(settings, (tomato, 5))
    draft = post.client.get(f"/api/messages/{new}").json()["draft"]
    line, version = draft["lines"][0], draft["version"]
    url = f"/api/drafts/{draft['id']}/lines/{line['id']}"
    assert post.client.post(url, json={"version": version, "sku": "60001"}, headers=ORIGIN).json() == {"ask_to_remember": False}
    assert post.client.post(url + "/remember", json={"version": version + 1}, headers=ORIGIN).status_code == 422
    with connect(post.db) as con:
        con.execute("INSERT INTO nicknames (customer_id, text, sku, clerk, created_at) VALUES (1, ?, '60001', 'דנה', '2026-12-24')", (key,))
    cucumber = send(post.client, "5 " + cucumber_words).json()["id"]
    handle(settings, (cucumber_words, 5))
    assert post.client.get(f"/api/messages/{cucumber}").json()["draft"]["lines"][0]["sku"] is None

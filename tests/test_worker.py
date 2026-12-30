import json
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import worker
from app.chooser import Choices
from app.db import connect
from app.inbox import add_message
from app.llm import NoAnswer
from app.main import create_app
from app.reader import Reading
from evals.sample_db import build as build_db

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=timezone.utc)
KNOWN, SHARED, UNKNOWN = "+972000000001", "+972000000003", "+972000000999"


def reading(*words, kind="order", usual=False):
    return Reading(kind=kind, usual=usual, needs_reply=None, remarks=[], lines=[
        {"action": "add", "words": w, "hebrew": w, "quantity": 2, "unit": None} for w in words])


class FakeLlm:
    """Answers the reader from a table of message texts; the chooser says that the first product fits."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def ask(self, step, system, user, shape):
        self.calls.append(step)
        if step == "chooser":
            rows = json.loads(user.removeprefix("<lines>").removesuffix("</lines>"))
            return Choices(lines=[{"line": r["line"], "plausible": list(r["products"])[:1]} for r in rows])
        answer = self.answers[user.split("\n")[1]]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    return build_db(tmp_path_factory.mktemp("worker"))


@pytest.fixture
def db(template, tmp_path):
    return Path(shutil.copy(template, tmp_path / "test.db"))


def put(db, text, phone=KNOWN, at=NOW, external_id=None):
    return add_message(db, external_id or f"{text}-{at}", phone, at, text=text)[0]


def rows(db, sql, *values):
    with connect(db) as con:
        return con.execute(sql, values).fetchall()


def message(db, message_id):
    return rows(db, "SELECT * FROM messages WHERE id = ?", message_id)[0]


def drafts(db, message_id):
    return rows(db, "SELECT * FROM drafts WHERE message_id = ?", message_id)


def lines(db, message_id):
    return rows(db, "SELECT l.* FROM draft_lines l JOIN drafts d ON d.id = l.draft_id WHERE d.message_id = ? ORDER BY l.id", message_id)


def near_notes(db, message_id):
    return [r["text"] for r in rows(db, "SELECT n.text FROM draft_notes n JOIN drafts d ON d.id = n.draft_id"
                                        " WHERE d.message_id = ? AND n.must_confirm = 1", message_id)]


def run(db, llm):
    done = []
    while (one := worker.process_next(db, llm)) is not None:
        done.append(one)
    return done


def test_a_message_becomes_a_draft(db):
    m = put(db, "a")
    assert run(db, FakeLlm({"a": reading("עגבניות", "וואסאבי")})) == [m]
    assert message(db, m)["status"] == "ready" and message(db, m)["reason"] is None
    first, second = lines(db, m)
    assert (first["words"], first["sku"], first["quantity"], first["origin"]) == ("עגבניות", "60001", 2, "message")
    assert (second["sku"], second["colour"], second["reason"]) == (None, "red", "לא נמצא בקטלוג · המילים לא נמצאו בהודעה · הכמות לא נמצאה בהודעה")
    draft, = drafts(db, m)
    assert draft["version"] == 1 and draft["status"] == "open" and draft["customer_id"]


def test_the_same_message_id_twice_gives_one_draft(db):
    first = add_message(db, "wamid-1", KNOWN, NOW, text="a")
    again = add_message(db, "wamid-1", KNOWN, NOW, text="a")
    assert first[1] and not again[1] and first[0] == again[0]
    llm = FakeLlm({"a": reading("עגבניות")})
    assert len(run(db, llm)) == 1 and len(rows(db, "SELECT * FROM drafts")) == 1
    assert add_message(db, "wamid-1", KNOWN, NOW, text="a") == (first[0], False)
    assert run(db, llm) == [] and message(db, first[0])["status"] == "ready"


@pytest.mark.parametrize("text, audio", [(None, None), ("a", "a.mp3")])
def test_a_message_is_text_or_audio(db, text, audio):
    with pytest.raises(ValueError):
        add_message(db, "x", KNOWN, NOW, text=text, audio_path=audio)


@pytest.mark.parametrize("problem, reason", [
    (NoAnswer("cap"), "cap"), (NoAnswer("off"), "off"), (NoAnswer("no_recording"), "no_recording"),
    (NoAnswer("failed"), "failed"), (KeyError("secret"), "failed"), (MemoryError(), "failed")])
def test_a_failure_goes_to_a_clerk_and_the_next_message_still_runs(db, problem, reason, caplog):
    bad, good = put(db, "secret words"), put(db, "b")
    run(db, FakeLlm({"secret words": problem, "b": reading("עגבניות")}))
    assert (message(db, bad)["status"], message(db, bad)["reason"], message(db, bad)["text"]) == ("manual", reason, "secret words")
    assert message(db, good)["status"] == "ready" and drafts(db, bad) == []
    assert "secret" not in caplog.text


@pytest.mark.parametrize("step", ["load_catalogue", "find_products", "choose", "build", "save_draft"])
def test_a_failure_in_any_step_goes_to_a_clerk(db, monkeypatch, step):
    m = put(db, "a")
    with monkeypatch.context() as patch:
        patch.setattr(worker, step, lambda *a, **k: 1 / 0)
        run(db, FakeLlm({"a": reading("עגבניות")}))
    assert message(db, m)["status"] == "manual" and drafts(db, m) == [] and lines(db, m) == []


def test_every_reason_has_a_text(db):
    assert {"off", "no_recording", "cap", "failed", "not an order", "no usual basket", "nothing to order", "recording"} == set(worker.MANUAL_TEXT)


def test_not_an_order_has_no_draft_and_no_second_call(db):
    m, llm = put(db, "a"), FakeLlm({"a": reading("משלוח", kind="not_order")})
    run(db, llm)
    assert message(db, m)["reason"] == "not an order" and drafts(db, m) == [] and llm.calls == ["reader"]


def test_an_empty_message_and_an_empty_transcript_need_no_model(db):
    empty, audio = put(db, "  "), add_message(db, "r", KNOWN, NOW, audio_path="r.mp3")[0]
    with connect(db) as con:
        con.execute("UPDATE messages SET transcript = ' ' WHERE id = ?", (audio,))
    llm = FakeLlm({})
    run(db, llm)
    assert llm.calls == [] and message(db, empty)["status"] == message(db, audio)["status"] == "manual"
    assert message(db, audio)["reason"] == "recording"


def test_restart_returns_unfinished_messages_to_the_queue(db):
    ids = {status: put(db, status) for status in ("queued", "transcribing", "processing", "ready", "approved", "manual")}
    with connect(db) as con:
        con.executemany("UPDATE messages SET status = ? WHERE id = ?", ids.items())
    assert worker.recover(db) == 2
    assert {s: message(db, i)["status"] for s, i in ids.items()} == {
        "queued": "queued", "transcribing": "queued", "processing": "queued", "ready": "ready", "approved": "approved", "manual": "manual"}


# R-02
@pytest.mark.parametrize("phone", [SHARED, UNKNOWN])
def test_no_customer_is_guessed(db, phone):
    m = put(db, "a", phone)
    run(db, FakeLlm({"a": reading("עגבניות")}))
    assert drafts(db, m)[0]["customer_id"] is None and message(db, m)["status"] == "ready"


def test_computing_again_keeps_the_draft_and_raises_the_version_without_reading_again(db):
    m, llm = put(db, "a", UNKNOWN), FakeLlm({"a": reading("עגבניות")})
    run(db, llm)
    before, = drafts(db, m)
    with connect(db) as con:
        con.execute("UPDATE messages SET chosen_customer_id = 1, status = 'queued' WHERE id = ?", (m,))
    run(db, llm)
    after, = drafts(db, m)
    assert (after["id"], after["version"], after["customer_id"], after["status"]) == (before["id"], before["version"] + 1, 1, "open")
    assert len(lines(db, m)) == 1 and llm.calls == ["reader"]


def test_a_failed_second_computation_leaves_the_old_draft_stale(db, monkeypatch):
    m = put(db, "a", UNKNOWN)
    run(db, FakeLlm({"a": reading("עגבניות")}))
    with connect(db) as con:
        con.execute("UPDATE messages SET chosen_customer_id = 1, status = 'queued' WHERE id = ?", (m,))
    monkeypatch.setattr(worker, "choose", lambda *a: (_ for _ in ()).throw(NoAnswer("no_recording")))
    run(db, FakeLlm({}))
    draft, = drafts(db, m)
    assert (draft["status"], draft["version"], len(lines(db, m))) == ("stale", 2, 1)
    assert message(db, m)["status"] == "manual"


# R-10
@pytest.mark.parametrize("gap, near", [(timedelta(hours=2), True), (timedelta(hours=2, seconds=1), False)])
def test_two_messages_of_one_customer_warn_each_other(db, gap, near):
    first, second = put(db, "a"), put(db, "b", at=NOW + gap)
    run(db, FakeLlm({"a": reading("עגבניות"), "b": reading("בצל")}))
    assert len(near_notes(db, first)) == len(near_notes(db, second)) == int(near)
    assert drafts(db, first)[0]["version"] == (2 if near else 1)


def test_after_approval_only_the_second_is_warned_and_it_says_so(db):
    llm = FakeLlm({"a": reading("עגבניות"), "b": reading("בצל")})
    first = put(db, "a")
    run(db, llm)
    with connect(db) as con:
        con.execute("UPDATE messages SET status = 'approved' WHERE id = ?", (first,))
    second = put(db, "b", at=NOW + timedelta(hours=1))
    run(db, llm)
    assert near_notes(db, first) == [] and "אושרה" in near_notes(db, second)[0]


def test_other_customers_and_non_orders_do_not_warn(db):
    llm = FakeLlm({"a": reading("עגבניות"), "b": reading("בצל"), "c": reading(kind="not_order")})
    ids = [put(db, "a"), put(db, "b", "+972000000002"), put(db, "c")]
    run(db, llm)
    assert [near_notes(db, i) for i in ids] == [[], [], []]


def test_a_third_message_adds_one_note_only(db):
    ids = [put(db, t) for t in "abc"]
    run(db, FakeLlm({t: reading("עגבניות") for t in "abc"}))
    assert [len(near_notes(db, i)) for i in ids] == [1, 1, 1]


def test_a_non_order_that_came_first_does_not_warn(db):
    put(db, "c")
    second = put(db, "a")
    run(db, FakeLlm({"a": reading("עגבניות"), "c": reading(kind="not_order")}))
    assert near_notes(db, second) == []


def confirm_notes(db):
    with connect(db) as con:
        con.execute("UPDATE draft_notes SET confirmed = 1")


def test_a_new_message_asks_again_after_the_note_was_confirmed(db):
    llm = FakeLlm({t: reading("עגבניות") for t in "abc"})
    first = put(db, "a")
    put(db, "b")
    run(db, llm)
    confirm_notes(db)
    version = drafts(db, first)[0]["version"]
    put(db, "c")
    run(db, llm)
    assert rows(db, "SELECT min(confirmed) FROM draft_notes")[0][0] == 0
    assert rows(db, "SELECT n.confirmed FROM draft_notes n JOIN drafts d ON d.id = n.draft_id WHERE d.message_id = ?", first)[0][0] == 0
    assert drafts(db, first)[0]["version"] == version + 1


@pytest.mark.parametrize("order", ["ab", "ba"])
def test_a_message_that_waits_for_typing_also_warns(db, order):
    ids = {t: put(db, t) for t in order}
    run(db, FakeLlm({"a": NoAnswer("failed"), "b": reading("עגבניות")}))
    assert message(db, ids["a"])["status"] == "manual" and near_notes(db, ids["b"]) == ["יש הודעה נוספת מהלקוח"]


def test_an_open_and_an_approved_neighbour_are_both_told(db):
    llm = FakeLlm({t: reading("עגבניות") for t in "abc"})
    first = put(db, "a")
    put(db, "b")
    run(db, llm)
    with connect(db) as con:
        con.execute("UPDATE messages SET status = 'approved' WHERE id = ?", (first,))
    third = put(db, "c")
    run(db, llm)
    assert near_notes(db, third) == ["יש הודעה נוספת מהלקוח", "יש הודעה נוספת מהלקוח, וההזמנה שלה כבר אושרה"]


def choose(db, message_id, customer):
    with connect(db) as con:
        con.execute("UPDATE messages SET chosen_customer_id = ?, status = 'queued' WHERE id = ?", (customer, message_id))


def test_two_branches_with_one_phone_stop_warning_once_both_are_known(db):
    llm = FakeLlm({"a": reading("עגבניות"), "b": reading("בצל")})
    first, second = put(db, "a", SHARED), put(db, "b", SHARED)
    run(db, llm)
    assert near_notes(db, first) and near_notes(db, second)
    choose(db, first, 3)
    run(db, llm)
    assert near_notes(db, first) and near_notes(db, second)  # the second may still be of the same branch
    choose(db, second, 4)
    run(db, llm)
    assert near_notes(db, first) == near_notes(db, second) == []


def test_the_note_stays_while_another_neighbour_is_left(db):
    llm = FakeLlm({t: reading("עגבניות") for t in "abc"})
    ids = [put(db, t, SHARED) for t in "abc"]
    run(db, llm)
    for message_id, customer, notes in zip(ids, (3, 4, 3), ([1, 1, 1], [1, 1, 1], [1, 0, 1])):
        choose(db, message_id, customer)
        run(db, llm)
        assert [len(near_notes(db, i)) for i in ids] == notes


def test_the_note_about_an_approved_neighbour_is_not_lost(db):
    llm = FakeLlm({t: reading("עגבניות") for t in "abc"})
    ids = [put(db, t, SHARED) for t in "abc"]
    run(db, llm)
    with connect(db) as con:
        con.execute("UPDATE messages SET status = 'approved', chosen_customer_id = 3 WHERE id = ?", (ids[0],))
    choose(db, ids[1], 3)
    run(db, llm)
    choose(db, ids[2], 4)
    run(db, llm)
    assert near_notes(db, ids[1]) == ["יש הודעה נוספת מהלקוח, וההזמנה שלה כבר אושרה"]


def test_the_note_stays_while_the_neighbour_is_computed_again(db):
    llm = FakeLlm({t: reading("עגבניות") for t in "abc"})
    first, second = put(db, "a"), put(db, "b", UNKNOWN)
    run(db, llm)
    choose(db, second, 1)
    run(db, llm)
    choose(db, second, 1)
    with connect(db) as con:  # a message of somebody else is handled first
        con.execute("INSERT INTO messages (id, external_id, phone, kind, text, received_at) VALUES (-1, 'other', '+972000000002', 'text', 'c', ?)", (NOW.isoformat(),))
    version = drafts(db, first)[0]["version"]
    assert worker.process_next(db, llm) == -1
    assert len(near_notes(db, first)) == 1 and drafts(db, first)[0]["version"] == version


@pytest.mark.parametrize("second", [NoAnswer("failed"), reading(kind="not_order")])
def test_a_false_note_goes_away_without_a_draft_too(db, second):
    first, other = put(db, "a", SHARED), put(db, "b", SHARED)
    run(db, FakeLlm({"a": reading("עגבניות"), "b": NoAnswer("failed")}))
    assert near_notes(db, first)
    choose(db, first, 3)
    run(db, FakeLlm({}))
    choose(db, other, 4)
    run(db, FakeLlm({"b": second}))
    assert near_notes(db, first) == []


def test_a_draft_that_did_not_change_keeps_its_version(db):
    first = put(db, "a")
    run(db, FakeLlm({"a": reading("עגבניות")}))
    put(db, "b", "+972000000002")
    run(db, FakeLlm({"b": reading("עגבניות")}))
    assert drafts(db, first)[0]["version"] == 1


def test_a_message_reaches_a_clerk_even_when_the_notes_fail(db, monkeypatch):
    m = put(db, "a")
    monkeypatch.setattr(worker, "warn_others", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        worker.process_next(db, FakeLlm({"a": reading("עגבניות")}))
    worker.give_up(db)
    assert (message(db, m)["status"], message(db, m)["reason"]) == ("manual", "failed")


def test_a_message_from_another_phone_warns_after_the_customer_is_chosen(db):
    llm = FakeLlm({"a": reading("עגבניות"), "b": reading("בצל")})
    first, second = put(db, "a"), put(db, "b", UNKNOWN)
    run(db, llm)
    assert near_notes(db, first) == near_notes(db, second) == []
    choose(db, second, 1)
    run(db, llm)
    assert len(near_notes(db, first)) == len(near_notes(db, second)) == 1


def test_a_late_result_never_touches_a_message_that_was_already_handled(db):
    class Slow(FakeLlm):
        def ask(self, *args):
            with connect(db) as con:  # meanwhile another server finished it and a clerk approved
                con.execute("UPDATE messages SET status = 'approved' WHERE id = ?", (m,))
            return super().ask(*args)

    m = put(db, "a")
    for answer in (reading("עגבניות"), NoAnswer("failed"), reading(kind="not_order")):
        with connect(db) as con:
            con.execute("UPDATE messages SET status = 'queued', reader_json = NULL WHERE id = ?", (m,))
        run(db, Slow({"a": answer}))
        assert message(db, m)["status"] == "approved" and drafts(db, m) == []


def test_a_broken_character_does_not_lose_the_message(db):
    m = put(db, "5 עגבניות \ud83d", external_id="broken")
    assert message(db, m)["text"].startswith("5 עגבניות ")


def test_two_workers_never_take_the_same_message(db):
    for n in range(20):
        put(db, str(n))
    taken = []

    def take():
        while (row := worker.claim(db)) is not None:
            taken.append(row["id"])

    threads = [threading.Thread(target=take) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(taken) == len(set(taken)) == 20


def wait_for(check):
    for _ in range(100):
        if check():
            return True
        time.sleep(0.05)
    return False


def test_the_worker_survives_a_database_error_and_does_not_pay_twice(db, monkeypatch):
    llm = FakeLlm({"a": reading("עגבניות"), "b": reading("בצל")})
    first, real, failures = put(db, "a"), worker.set_manual, []

    def broken(con, message_id, reason):
        if not failures:
            failures.append(1)
            raise OSError("disk full")
        real(con, message_id, reason)

    monkeypatch.setattr(worker, "set_manual", broken)
    monkeypatch.setattr(worker, "build", lambda *a: 1 / 0)
    w = worker.Worker(db, llm)
    w.start()
    assert wait_for(lambda: message(db, first)["status"] == "manual")
    assert failures and w.alive() and llm.calls == ["reader"]
    w.stop()
    assert not w.alive()


def test_the_server_processes_messages_and_reports_its_worker(settings):
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health").json()["worker"] == "ok"
        m = add_message(settings.db_path, "x", KNOWN, NOW, text="שלום")[0]
        app.state.worker.wake()
        assert wait_for(lambda: message(settings.db_path, m)["status"] == "manual")
        assert message(settings.db_path, m)["reason"] == "off"
        app.state.worker.stop()
        response = client.get("/health")
        assert response.status_code == 503 and response.json()["worker"] == "error"


def test_the_server_recovers_at_start(settings):
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000"):
        pass
    m = put(settings.db_path, "a")
    with connect(settings.db_path) as con:
        con.execute("UPDATE messages SET status = 'processing' WHERE id = ?", (m,))
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000"):
        assert wait_for(lambda: message(settings.db_path, m)["reason"] == "off")

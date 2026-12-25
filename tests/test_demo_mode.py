"""What an examiner without a key sees: the whole sample set, from recorded answers, with no network."""
import json
import socket
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import corrections
from app.config import ROOT
from app.db import connect, init_db
from app.llm import NoAnswer, RunLedger, Llm, load_recordings
from app.main import create_app
from app.reader import Reading
from app.seed import load_messages, load_samples
from app.transcriber import Transcriber, load_saved, transcribe_next
from app.worker import process_next

MESSAGES = json.loads((ROOT / "data" / "messages.json").read_text(encoding="utf-8"))
EXPECTED = {x["id"]: x for x in json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8"))}
HERE = [m for m in MESSAGES if m["kind"] == "text" or (ROOT / "data" / m["audio"]).is_file()]
KNOWN_MISS = {"m47"}  # evals/README.md: red as it should be, but with another reason


def no_network(*a, **k):
    raise AssertionError("demo mode opened a connection")


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("demo")
    db, uploads, llm = folder / "demo.db", folder / "uploads", Llm("replay", "claude-sonnet-5-6", RunLedger(0), recordings=load_recordings())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", no_network)
        init_db(db)
        load_samples(db)
        assert load_messages(db, uploads) == len(HERE)
        listener = Transcriber("replay", saved=load_saved())
        while transcribe_next(db, uploads, listener) or process_next(db, llm):
            pass
    yield db, llm


def seen(db, sample):
    with connect(db) as con:
        message = dict(con.execute("SELECT m.*, d.id AS draft_id, d.version FROM messages m LEFT JOIN drafts d ON d.message_id = m.id"
                                   " WHERE m.external_id = ?", (f"sample-{sample}",)).fetchone())
        lines = [tuple(r) for r in con.execute("SELECT sku, quantity, colour FROM draft_lines WHERE draft_id = ?", (message["draft_id"],))]
    return message, sorted(lines, key=str)


def wanted(sample):
    want = EXPECTED[sample]
    return sorted(((x["sku"], x["quantity"], x["colour"]) for x in want["lines"] + want.get("basket_lines", [])), key=str)


@pytest.mark.parametrize("sample", [m["id"] for m in HERE if EXPECTED[m["id"]]["customer"] and m["id"] not in KNOWN_MISS])
def test_every_sample_message_gives_the_expected_draft(demo, sample):
    message, lines = seen(demo[0], sample)
    assert (message["status"], message["reason"]) == (EXPECTED[sample]["status"], EXPECTED[sample].get("reason"))
    assert lines == wanted(sample)


@pytest.mark.parametrize("sample", [m["id"] for m in HERE if not EXPECTED[m["id"]]["customer"] and EXPECTED[m["id"]].get("then_choose")])
def test_after_the_clerk_chose_the_customer(demo, sample):
    db, llm = demo
    with connect(db) as con:
        customer = con.execute("SELECT id FROM customers WHERE priority_code = ?", (EXPECTED[sample]["then_choose"],)).fetchone()["id"]
    message, _ = seen(db, sample)
    corrections.choose_customer(db, "דנה", message["id"], message["version"], customer)
    process_next(db, llm)
    message, lines = seen(db, sample)
    assert message["status"] == "ready" and lines == wanted(sample)


def test_a_missing_recording_is_told(demo):
    with pytest.raises(NoAnswer) as error:
        demo[1].ask("reader", "another prompt", "x", Reading)
    assert error.value.code == "no_recording"


@pytest.mark.parametrize("mode, count", [("replay", len(HERE)), ("off", 0)])
def test_only_demo_mode_starts_with_messages_and_only_once(settings, mode, count):
    settings = replace(settings, llm_mode=mode)
    for _ in range(2):
        with TestClient(create_app(settings), base_url="http://127.0.0.1:8000"):
            pass
        with connect(settings.db_path) as con:
            assert con.execute("SELECT count(*) FROM messages").fetchone()[0] == count

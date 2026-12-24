import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as Obj

import anthropic
import httpx2 as httpx  # the HTTP package of the Anthropic SDK
import pytest
from pydantic import BaseModel

from app import config, llm
from app.db import connect, init_db
from app.llm import Call, DailyLedger, Llm, NoAnswer, RunLedger, cost, recording_key

SONNET = "claude-sonnet-5-6"
REQUEST = httpx.Request("POST", "https://example.invalid")


class Shape(BaseModel):
    word: str
    amount: float | None


def reply(text='{"word": "טחינה", "amount": 2}', stop="end_turn", tokens=(1000, 100)):
    content = [Obj(type="thinking", thinking="")] + ([Obj(type="text", text=text)] if text is not None else [])
    return Obj(stop_reason=stop, content=content, usage=Obj(input_tokens=tokens[0], output_tokens=tokens[1]))


def status_error(code, **headers):
    return anthropic.APIStatusError("x", response=httpx.Response(code, request=REQUEST, headers=headers), body=None)


class FakeClient:
    def __init__(self, *results):
        self.results, self.requests, self.waits = list(results), [], []
        self.messages = Obj(create=self.create)

    def create(self, **request):
        self.requests.append(request)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def live(*results, cap=5.0):
    client, ledger = FakeClient(*results), RunLedger(cap)
    return Llm("live", SONNET, ledger, client, sleep=lambda s: client.waits.append(s)), client, ledger


def ask(gateway):
    return gateway.ask("reader", "system", "user", Shape)


def spend(usd):
    return Call("2026-12-24T10:00:00Z", "reader", SONNET, 1, 1, usd, 1, True)


def test_a_good_answer_is_returned_and_logged_with_its_cost():
    gateway, client, ledger = live(reply())
    assert ask(gateway) == Shape(word="טחינה", amount=2)
    call = ledger.calls[0]
    assert (call.tokens_in, call.tokens_out, call.ok) == (1000, 100, True)
    assert call.cost_usd == pytest.approx((1000 * 2 + 100 * 10) * 1.1 / 1_000_000)
    assert len(client.requests) == 1


def test_request_has_the_time_limit_the_us_region_and_the_shape():
    gateway, client, _ = live(reply())
    ask(gateway)
    request = client.requests[0]
    assert request["timeout"] == 60 and request["inference_geo"] == "us" and request["model"] == SONNET
    assert request["output_config"]["format"]["schema"]["required"] == ["word", "amount"]
    assert request["output_config"]["effort"] == "low" and request["max_tokens"] == 8000
    assert request["system"] == "system" and request["messages"] == [{"role": "user", "content": "user"}]


@pytest.mark.parametrize("first", [
    anthropic.APITimeoutError(REQUEST), anthropic.APIConnectionError(request=REQUEST),
    status_error(429), status_error(500), status_error(529),
    reply(text='{"word": "חת', stop="max_tokens"), reply(text=None, stop="schema_enforcement_failed"),
    reply(text="not json"), reply(text=None), Obj(stop_reason="end_turn"), None, ValueError("x"),
    Obj(stop_reason="end_turn", content=None, usage=Obj(input_tokens=1, output_tokens=1)), reply(tokens=(None, None)),
])
def test_one_retry_and_then_the_answer(first):
    gateway, client, ledger = live(first, reply())
    assert ask(gateway).amount == 2
    assert [c.ok for c in ledger.calls] == [False, True]


def test_two_failures_are_a_clear_failure_and_there_is_no_third_try():
    gateway, client, ledger = live(anthropic.APITimeoutError(REQUEST), status_error(500), reply())
    with pytest.raises(NoAnswer) as failure:
        ask(gateway)
    assert failure.value.code == "failed"
    assert len(client.requests) == len(ledger.calls) == 2


@pytest.mark.parametrize("result", [status_error(400), status_error(401), reply(text="no", stop="refusal")])
def test_no_retry_when_it_cannot_help(result):
    gateway, client, _ = live(result, reply())
    with pytest.raises(NoAnswer) as failure:
        ask(gateway)
    assert failure.value.code == "failed" and len(client.requests) == 1


def test_a_cut_answer_is_charged():
    gateway, _, ledger = live(reply(text="{", stop="max_tokens", tokens=(1000, 8000)), reply())
    ask(gateway)
    assert ledger.calls[0].cost_usd == cost(SONNET, 1000, 8000)


@pytest.mark.parametrize("result, charged", [
    (anthropic.APITimeoutError(REQUEST), True), (status_error(500), True), (status_error(504), True), (None, True),
    (status_error(529), False), (status_error(429), False), (status_error(400), False),
])
def test_an_unknown_cost_is_charged_at_the_worst_case(result, charged):
    gateway, _, ledger = live(result, reply())
    try:
        ask(gateway)
    except NoAnswer:
        pass
    assert (ledger.calls[0].cost_usd >= cost(SONNET, 0, 8000)) if charged else (ledger.calls[0].cost_usd == 0)


@pytest.mark.parametrize("error, wait", [
    (status_error(429), 1), (status_error(429, **{"retry-after": "5"}), 5), (status_error(529, **{"retry-after": "900"}), 10),
    (status_error(503, **{"retry-after": "soon"}), 1), (status_error(429, **{"retry-after": "nan"}), 1), (anthropic.APITimeoutError(REQUEST), 0),
    (anthropic.APIConnectionError(request=REQUEST), 1),
])
def test_wait_before_the_retry_is_short_and_bounded(error, wait):
    gateway, client, _ = live(error, reply())
    ask(gateway)
    assert client.waits == [wait]


def test_no_wait_after_the_last_try():
    gateway, client, _ = live(status_error(529), status_error(529))
    with pytest.raises(NoAnswer):
        ask(gateway)
    assert len(client.waits) == 1


def test_a_paid_answer_survives_a_broken_cost_log_and_still_counts():
    gateway, client, ledger = live(reply(), reply(), cap=0.001)

    def broken(call):
        raise OSError("disk")

    ledger.add = broken
    assert ask(gateway).amount == 2
    with pytest.raises(NoAnswer) as failure:
        ask(gateway)
    assert failure.value.code == "cap" and len(client.requests) == 1


def test_a_call_that_was_not_stored_is_stored_later():
    gateway, _, ledger = live(reply(), reply())
    working, ledger.add = ledger.add, lambda call: 1 / 0
    ask(gateway)
    assert ledger.calls == [] and len(gateway.unlogged) == 1
    ledger.add = working
    ask(gateway)
    assert len(ledger.calls) == 2 and gateway.unlogged == []


@pytest.mark.parametrize("cause, charged", [
    (httpx.ConnectError("x"), False), (httpx.ConnectTimeout("x"), False), (httpx.ReadTimeout("x"), True), (httpx.ReadError("x"), True)])
def test_an_outage_before_sending_is_free(monkeypatch, cause, charged):
    def server(request):
        raise cause

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    ledger = RunLedger()
    client = llm.live_client(httpx.Client(transport=httpx.MockTransport(server)))
    with pytest.raises(NoAnswer):
        ask(Llm("live", SONNET, ledger, client, sleep=lambda s: None))
    assert len(ledger.calls) == 2 and (ledger.spent() > 0) == charged


@pytest.mark.parametrize("mode", ["live", "replay"])
def test_broken_characters_do_not_escape_as_another_error(mode):
    gateway, client, _ = live(reply())
    gateway.mode = mode
    if mode == "live":
        gateway.ask("reader", "system", "שמן \ud83d", Shape)
        client.requests[0]["messages"][0]["content"].encode("utf-8")
    else:
        with pytest.raises(NoAnswer):
            gateway.ask("reader", "system", "שמן \ud83d", Shape)


def test_a_quickly_dropped_connection_is_charged_little():
    error = anthropic.APIConnectionError(request=REQUEST)
    gateway, _, ledger = live(error, reply())
    ask(gateway)
    assert 0 < ledger.calls[0].cost_usd < cost(SONNET, 1000, 100)


def test_no_call_when_the_spending_cannot_be_read():
    gateway, client, ledger = live(reply())
    ledger.spent = lambda: 1 / 0
    with pytest.raises(NoAnswer) as failure:
        ask(gateway)
    assert failure.value.code == "failed" and client.requests == []


def test_a_broken_recording_is_a_failure_without_its_text():
    key = recording_key("reader", "system", "user", anthropic.transform_schema(Shape))
    with pytest.raises(NoAnswer) as failure:
        ask(Llm("replay", SONNET, RunLedger(), recordings={key: {"word": ["סוד"]}}))
    assert failure.value.code == "failed" and "סוד" not in str(failure.value)
    assert failure.value.__suppress_context__


@pytest.mark.parametrize("model, price", [("claude-haiku-5-5", 0.6), ("claude-sonnet-5-6", 12), ("claude-opus-5-6", 24)])
def test_prices(model, price):
    assert cost(model, 1_000_000, 1_000_000) == pytest.approx(price * 1.1)


def test_the_app_uses_the_configured_mode_model_and_cap(settings):
    gateway = llm.app_llm(config.Settings(settings.db_path, "off", "claude-haiku-5-5", 3.0))
    assert (gateway.mode, gateway.model) == ("off", "claude-haiku-5-5")
    assert isinstance(gateway.ledger, DailyLedger) and gateway.ledger.cap_usd == 3.0
    assert gateway.ledger.db_path == settings.db_path


@pytest.mark.parametrize("spent, allowed", [(4.99, True), (5.00, False), (5.01, False)])
def test_cap(spent, allowed):
    gateway, client, ledger = live(reply())
    ledger.add(spend(spent))
    if allowed:
        ask(gateway)
    else:
        with pytest.raises(NoAnswer) as failure:
            ask(gateway)
        assert failure.value.code == "cap"
    assert len(client.requests) == int(allowed)


def test_the_retry_also_respects_the_cap():
    gateway, client, _ = live(reply(text="{", stop="max_tokens", tokens=(1000, 100)), reply(), cap=0.001)
    with pytest.raises(NoAnswer) as failure:
        ask(gateway)
    assert failure.value.code == "cap" and len(client.requests) == 1


def test_off_never_calls():
    client = FakeClient(reply())
    with pytest.raises(NoAnswer) as failure:
        ask(Llm("off", SONNET, RunLedger(), client))
    assert failure.value.code == "off" and client.requests == []


def test_replay_returns_the_recording_without_a_call_or_a_cost():
    key = recording_key("reader", "system", "user", anthropic.transform_schema(Shape))
    client, ledger = FakeClient(), RunLedger()
    gateway = Llm("replay", SONNET, ledger, client, {key: {"word": "טחינה", "amount": None}})
    assert ask(gateway) == Shape(word="טחינה", amount=None)
    assert client.requests == [] and ledger.calls == []


def test_replay_without_a_recording_says_so():
    with pytest.raises(NoAnswer) as failure:
        ask(Llm("replay", SONNET, RunLedger()))
    assert failure.value.code == "no_recording"


def test_recording_key_changes_with_every_part():
    schema = anthropic.transform_schema(Shape)
    parts = [("reader", "s", "u", schema), ("chooser", "s", "u", schema), ("reader", "S", "u", schema),
             ("reader", "s", "U", schema), ("reader", "s", "u", {}), ("reader", "su", "", schema)]
    assert len({recording_key(*p) for p in parts}) == len(parts)


def test_daily_ledger_counts_the_israeli_day_only(settings):
    init_db(settings.db_path)
    now = datetime(2026, 12, 24, 22, 30, tzinfo=timezone.utc)  # 00:30 on the 25th in Israel
    ledger = DailyLedger(settings.db_path, 5.0, now=lambda: now)
    for at, usd in [("2026-12-24T21:59:59Z", 4.0), ("2026-12-24T22:00:00Z", 1.0), ("2026-12-24T22:10:00Z", 0.5)]:
        ledger.add(Call(at, "reader", SONNET, 1, 1, usd, 1, True))
    assert ledger.spent() == 1.5
    ledger.now = lambda: now - timedelta(hours=1)
    assert ledger.spent() == 5.5


def test_daily_ledger_writes_the_whole_call(settings):
    init_db(settings.db_path)
    gateway = Llm("live", SONNET, DailyLedger(settings.db_path, 5.0), FakeClient(reply()))
    ask(gateway)
    with connect(settings.db_path) as con:
        row = dict(con.execute("SELECT * FROM llm_calls").fetchone())
    assert (row["step"], row["model"], row["tokens_in"], row["tokens_out"], row["ok"]) == ("reader", SONNET, 1000, 100, 1)
    assert row["cost_usd"] > 0


def test_an_eval_run_does_not_touch_the_app_log(settings):
    init_db(settings.db_path)
    gateway, _, ledger = live(reply())
    ask(gateway)
    assert RunLedger().cap_usd == 5 and ledger.spent() > 0
    with connect(settings.db_path) as con:
        assert con.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 0


def test_the_real_sdk_sends_what_we_expect_and_does_not_retry_by_itself(monkeypatch):
    seen = []

    def server(request):
        seen.append(json.loads(request.content))
        if len(seen) == 1:
            return httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "x"}})
        return httpx.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": SONNET, "stop_reason": "end_turn",
            "content": [{"type": "text", "text": '{"word": "שמן", "amount": 1.5}'}],
            "usage": {"input_tokens": 10, "output_tokens": 5}})

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(llm, "RETRY_WAIT_SECONDS", 0)
    client = llm.live_client(httpx.Client(transport=httpx.MockTransport(server)))
    ledger = RunLedger()
    assert ask(Llm("live", SONNET, ledger, client)) == Shape(word="שמן", amount=1.5)
    assert len(seen) == 2 and [c.ok for c in ledger.calls] == [False, True]
    assert seen[1]["inference_geo"] == "us" and seen[1]["output_config"]["format"]["type"] == "json_schema"


def test_connections_do_not_wait_for_a_broken_ipv6_route(monkeypatch):
    seen = {}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(llm.httpx2, "HTTPTransport", lambda **kw: seen.update(kw) or httpx.MockTransport(lambda r: None))
    llm.live_client()
    assert seen["local_address"] == "0.0.0.0"


def test_live_mode_without_a_key_does_not_start(monkeypatch, settings):
    monkeypatch.setenv("ANTHROPIC_API_KEY", " ")
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        llm.app_llm(config.Settings(settings.db_path, "live"))


def test_the_key_is_not_in_the_settings(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-value")
    assert "test-key-value" not in repr(config.load_settings())


def test_unknown_model_is_refused():
    with pytest.raises(ValueError, match="no price"):
        Llm("off", "claude-unknown", RunLedger())


@pytest.mark.parametrize("value", ["0", "-1", "20.01", "nan"])
def test_a_bad_cap_is_refused(monkeypatch, value):
    monkeypatch.setenv("LLM_DAILY_CAP_USD", value)
    with pytest.raises(ValueError, match="LLM_DAILY_CAP_USD"):
        config.load_settings()


def test_failure_text_has_no_message_content():
    gateway, _, _ = live(reply(text="סוד של לקוח"), reply(text="סוד של לקוח"))
    with pytest.raises(NoAnswer) as failure:
        ask(gateway)
    assert "סוד" not in str(failure.value)

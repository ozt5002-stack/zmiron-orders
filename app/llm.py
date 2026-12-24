"""The only place that calls Claude: mode, retry, time limit, spending cap and cost log.

Modes: `live` calls Claude, `replay` returns recorded answers (demo, no key), `off` never answers.
Nothing here decides anything about an order. A failure is always a NoAnswer, and the caller
sends the message to a clerk (R-18, R-19).
"""
import hashlib
import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol, TypeVar
from zoneinfo import ZoneInfo

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import ROOT, Settings
from app.db import connect

log = logging.getLogger(__name__)

ISRAEL = ZoneInfo("Asia/Jerusalem")
RECORDINGS = ROOT / "data" / "recorded_answers.json"
TIMEOUT_SECONDS = 60
TRIES = 2
MAX_TOKENS = 8000  # thinking counts towards this limit
GEO = "us"  # architecture D-12
GEO_PRICE = 1.1
# USD per million tokens (in, out), read on 2026-12-24
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
}
Answer = TypeVar("Answer", bound=BaseModel)


class NoAnswer(Exception):
    """`code` is one of: off, no_recording, cap, failed."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass(frozen=True)
class Call:
    at: str
    step: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    ms: int
    ok: bool


class Ledger(Protocol):
    cap_usd: float

    def spent(self) -> float: ...
    def add(self, call: Call) -> None: ...


class DailyLedger:
    """The app's spending, per calendar day in Israel (R-19)."""

    def __init__(self, db_path: Path, cap_usd: float, now=lambda: datetime.now(timezone.utc)):
        self.db_path, self.cap_usd, self.now = db_path, cap_usd, now

    def spent(self) -> float:
        midnight = self.now().astimezone(ISRAEL).replace(hour=0, minute=0, second=0, microsecond=0)
        with connect(self.db_path) as con:
            row = con.execute("SELECT total(cost_usd) FROM llm_calls WHERE at >= ?", (utc_text(midnight),)).fetchone()
        return row[0]

    def add(self, call: Call) -> None:
        with connect(self.db_path) as con:
            con.execute(
                "INSERT INTO llm_calls (at, step, model, tokens_in, tokens_out, cost_usd, ms, ok)"
                " VALUES (:at, :step, :model, :tokens_in, :tokens_out, :cost_usd, :ms, :ok)", asdict(call))


class RunLedger:
    """One eval run: its own cap, and nothing written to the app's log."""

    def __init__(self, cap_usd: float = 5.0):
        self.cap_usd, self.calls = cap_usd, []

    def spent(self) -> float:
        return sum(c.cost_usd for c in self.calls)

    def add(self, call: Call) -> None:
        self.calls.append(call)


def utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cost(model: str, tokens_in: int, tokens_out: int) -> float:
    price_in, price_out = PRICES[model]
    return (tokens_in * price_in + tokens_out * price_out) * GEO_PRICE / 1_000_000


def recording_key(step: str, system: str, user: str, schema: dict) -> str:
    """Any change to the prompt, the answer's shape or the input gives another key."""
    text = json.dumps([step, system, user, schema], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Llm:
    def __init__(self, mode: str, model: str, ledger: Ledger, client=None, recordings: dict | None = None, effort: str = "low"):
        if model not in PRICES:
            raise ValueError(f"no price for model {model!r}; known: {', '.join(PRICES)}")
        if mode == "live" and client is None:
            raise ValueError("live mode needs a client")
        self.mode, self.model, self.ledger, self.client = mode, model, ledger, client
        self.recordings, self.effort = recordings or {}, effort

    def ask(self, step: str, system: str, user: str, shape: type[Answer]) -> Answer:
        """One question, one answer in the given shape, or NoAnswer."""
        schema = anthropic.transform_schema(shape)
        if self.mode == "off":
            raise NoAnswer("off")
        if self.mode == "replay":
            key = recording_key(step, system, user, schema)
            if key not in self.recordings:
                raise NoAnswer("no_recording", step)
            return shape.model_validate(self.recordings[key])
        problem = ""
        for _ in range(TRIES):
            if self.ledger.spent() >= self.ledger.cap_usd:
                raise NoAnswer("cap", step)
            answer, problem, again = self._call(step, system, user, shape, schema)
            if answer is not None:
                return answer
            log.warning("model call failed: step=%s problem=%s", step, problem)
            if not again:
                break
        raise NoAnswer("failed", problem)

    def _call(self, step, system, user, shape, schema) -> tuple[Answer | None, str, bool]:
        """Returns (answer, problem, worth another try). Never puts message text in the problem."""
        started = time.monotonic()
        # With no response there is no token count, so a guess is charged: a Hebrew or Arabic
        # letter is at most about one token. Better to reach the cap early than to miss spending.
        tokens_in, tokens_out, answer, problem, again = len(system) + len(user), 0, None, "", True
        try:
            response = self.client.messages.create(
                model=self.model, max_tokens=MAX_TOKENS, inference_geo=GEO, timeout=TIMEOUT_SECONDS,
                system=system, messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}})
            tokens_in, tokens_out = response.usage.input_tokens, response.usage.output_tokens
            if response.stop_reason == "end_turn":
                answer = shape.model_validate_json([b.text for b in response.content if b.type == "text"][-1])
            else:
                problem, again = f"stop reason {response.stop_reason}", response.stop_reason != "refusal"
        except (ValidationError, IndexError):
            problem = "answer does not match the shape"
        except anthropic.APIStatusError as error:
            problem, tokens_in = f"status {error.status_code}", 0  # rejected before the model ran
            again = error.status_code in (408, 409, 429) or error.status_code >= 500
        except anthropic.APIError as error:
            problem = type(error).__name__  # a timeout or a broken connection
        finally:
            self.ledger.add(Call(
                at=utc_text(datetime.now(timezone.utc)), step=step, model=self.model, tokens_in=tokens_in,
                tokens_out=tokens_out, cost_usd=cost(self.model, tokens_in, tokens_out),
                ms=round((time.monotonic() - started) * 1000), ok=answer is not None))
        return answer, problem, again


def live_client(http_client=None) -> anthropic.Anthropic:
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise ValueError("LLM_MODE=live needs ANTHROPIC_API_KEY in .env")
    return anthropic.Anthropic(api_key=key, max_retries=0, http_client=http_client)  # retries are counted here, not hidden in the SDK


def load_recordings(path: Path = RECORDINGS) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def app_llm(settings: Settings) -> Llm:
    """The gateway that the app uses, built from the settings."""
    return Llm(
        settings.llm_mode, settings.llm_model, DailyLedger(settings.db_path, settings.daily_cap_usd),
        client=live_client() if settings.llm_mode == "live" else None,
        recordings=load_recordings() if settings.llm_mode == "replay" else None)

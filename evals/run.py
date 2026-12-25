"""Score the AI steps against evals/expected.json.  python -m evals.run --step reader

Calls Claude and costs money: each run stops at its own cap of 5 USD.
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from app.config import ROOT, Settings, load_settings
from app.chooser import choose
from app.llm import Llm, NoAnswer, RunLedger, live_client
from app.matcher import Catalogue, find_products
from app.reader import ReadLine, read
from evals.sample_db import sample_catalogue
from evals.score import score_candidates, score_chooser, score_reader

RESULTS = ROOT / "evals" / "results"
WORKERS = 6
SETS = {"main": ("data/messages.json", "evals/expected.json"), "fresh": ("evals/fresh_messages.json", "evals/fresh_expected.json")}


def load(name: str) -> list[dict]:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))] if ordered else 0.0


def run_reader(llm: Llm, messages: list[dict]) -> list[dict]:
    def one(message):
        started = time.monotonic()
        try:
            answer, problem = read(llm, message["text"]).model_dump(), None
        except NoAnswer as error:
            answer, problem = None, str(error)
        return {"id": message["id"], "answer": answer, "problem": problem, "seconds": round(time.monotonic() - started, 1)}

    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(one, messages))


def latest(step: str, name: str = "main", model: str = Settings.llm_model) -> dict:
    """The newest saved run of one model; by default the model that the product uses."""
    files = sorted(RESULTS.glob(f"{step}-{name}-{model}-*.json"), key=lambda p: p.stem[-15:])
    if not files:
        raise SystemExit(f"no saved {step} run of {model}; run --step {step} first")
    return saved(files[-1].name)


def saved(file: str) -> dict:
    return {"file": file, **json.loads((RESULTS / file).read_text(encoding="utf-8"))}


def run_chooser(llm: Llm, catalogue: Catalogue, readings: list[dict]) -> list[dict]:
    def one(row):
        lines = [ReadLine(**line) for line in (row["answer"] or {"lines": []})["lines"] if line["action"] == "add"]
        matches = [find_products(catalogue, line.words, line.hebrew) for line in lines]
        started, problem = time.monotonic(), None
        try:
            choices = choose(llm, catalogue, list(zip(lines, matches)))
        except NoAnswer as error:
            choices, problem = [], str(error)
        return {"id": row["id"], "problem": problem, "seconds": round(time.monotonic() - started, 1), "answer": [
            {"words": line.words, "plausible": list(choice.plausible), "by_model": choice.by_model}
            for line, choice in zip(lines, choices)]}

    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(one, readings))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", choices=["reader", "chooser"], default="reader",
                        help="chooser: starts from the latest saved reader answers")
    parser.add_argument("--model")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--only", help="message ids, separated by commas")
    parser.add_argument("--cap", type=float, default=5.0)
    parser.add_argument("--set", choices=["main", "fresh"], default="main", help="fresh: messages written by someone who did not write the prompt")
    args = parser.parse_args()
    if args.step == "chooser" and args.set == "fresh":
        parser.error("the fresh messages have no SKUs to score the chooser against")

    settings = load_settings()  # reads .env
    ledger = RunLedger(min(args.cap, 5.0))
    llm = Llm("live", args.model or settings.llm_model, ledger, live_client(), effort=args.effort)
    messages, expected = (load(name) for name in SETS[args.set])
    if args.only:
        wanted = set(args.only.split(","))
        messages, expected = ([row for row in rows if row["id"] in wanted] for rows in (messages, expected))
    catalogue, extra = sample_catalogue(), {}

    if args.step == "chooser":
        reading = latest("reader", args.set, llm.model)
        ids = {m["id"] for m in messages}
        answers = run_chooser(llm, catalogue, [row for row in reading["answers"] if row["id"] in ids])
        report = score_chooser(expected, {a["id"]: [(line, line["plausible"]) for line in a["answer"]] for a in answers})
        extra = {"reader_answers": reading["file"], "messages_with_a_call": sum(any(x["by_model"] for x in a["answer"]) for a in answers)}
    else:
        answers = run_reader(llm, messages)
        report = score_reader(expected, answers, {m["id"]: m["text"] for m in messages})
        if args.set == "main":  # the fresh set has no SKUs
            report["scores"]["right_product_offered"], misses = score_candidates(
                expected, answers, lambda line: find_products(catalogue, line["words"], line["hebrew"]).candidates)
            report["misses"] += misses

    good = [c for c in ledger.calls if c.ok]  # the tokens of a failed call are a guess
    seconds = [a["seconds"] for a in answers]
    report["run"] = {
        "at": datetime.now().isoformat(timespec="seconds"), "step": args.step, "set": args.set, "model": llm.model, "effort": args.effort,
        "messages": len(messages), **extra, "calls": len(ledger.calls), "failed_calls": sum(not c.ok for c in ledger.calls),
        "tokens_in_per_call": round(sum(c.tokens_in for c in good) / max(len(good), 1)),
        "tokens_out_per_call": round(sum(c.tokens_out for c in good) / max(len(good), 1)),
        "cost_usd": round(sum(c.cost_usd for c in good), 4),
        "failed_calls_charged_usd": round(sum(c.cost_usd for c in ledger.calls if not c.ok), 4),
        "seconds_median": percentile(seconds, 0.5), "seconds_p95": percentile(seconds, 0.95),
    }
    RESULTS.mkdir(exist_ok=True)
    name = f"{args.step}-{args.set}-{llm.model}-{args.effort}-{datetime.now():%Y%m%d-%H%M%S}.json"
    (RESULTS / name).write_text(json.dumps({**report, "answers": answers}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")

    for key, value in report["run"].items():
        print(f"{key:24} {value}")
    for key, (good, total) in report["scores"].items():
        print(f"{key:24} {good}/{total}  {good / total:.1%}" if total else f"{key:24} -")
    for miss in report["misses"]:
        print("MISS", json.dumps(miss, ensure_ascii=False))
    print("saved", Path("evals") / "results" / name)
    return 0 if report["must_pass_ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

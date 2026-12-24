"""Build the drafts from the latest saved model answers and score them.  python -m evals.draft   (free, no model)"""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from app.basket import load_history
from app.chooser import Choice
from app.db import connect
from app.matcher import find_products, load_catalogue
from app.reader import Reading
from app.rules import Draft, build, is_near, know_customer
from evals.run import RESULTS, latest_reading, load
from evals.sample_db import build as build_db
from evals.score import pair_lines

# The words of the answer key -> the codes of app/rules.py, where they differ.
WHY = {"several products, one bought in 90 days": "one bought in 90 days", "quantity missing, usual proposed": "usual quantity proposed",
       "usual 3 + 2": "usual plus", "not a whole or half": "bad quantity", "not a whole number": "bad quantity"}


def latest_choices() -> dict[str, list[dict]]:
    files = sorted(RESULTS.glob("chooser-main-*.json"), key=lambda p: p.stem[-15:])
    return {a["id"]: a["answer"] for a in json.loads(files[-1].read_text(encoding="utf-8"))["answers"]}


def saved_drafts() -> dict[str, Draft]:
    """The customer of the answer key is used: when a clerk has to choose one, the draft after that choice."""
    readings = {a["id"]: Reading(**a["answer"]) for a in latest_reading("main")["answers"]}
    choices, expected = latest_choices(), {x["id"]: x for x in load("evals/expected.json")}
    drafts = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, connect(build_db(Path(folder))) as con:
        catalogue = load_catalogue(con)
        ids = {r["priority_code"]: r["id"] for r in con.execute("SELECT id, priority_code FROM customers")}
        messages = load("data/messages.json")
        who = {x: expected[x]["customer"] or expected[x]["then_choose"] for x in expected}
        for m in messages:
            reading, at = readings[m["id"]], datetime.fromisoformat(m["received_at"])
            customer = know_customer(load_history(con, ids[who[m["id"]]], at), at)
            # R-10 by the known customer or the phone. A choice by the clerk could join m06 to m02; the key judges each alone.
            near = any(o["id"] != m["id"] and is_near(at, datetime.fromisoformat(o["received_at"]))
                       and (expected[o["id"]]["customer"] or o["phone"]) == (expected[m["id"]]["customer"] or m["phone"]) for o in messages)
            adds = [line for line in reading.lines if line.action == "add"]
            drafts[m["id"]] = build(
                reading, [(line, find_products(catalogue, line.words, line.hebrew), Choice(tuple(c["plausible"]), c["by_model"]))
                          for line, c in zip(adds, choices[m["id"]], strict=True)],
                m["text"], catalogue, customer, near=("open",) if near else ())
    return drafts


def score_drafts(expected: list[dict], drafts: dict[str, Draft]) -> dict:
    names = ("product", "quantity", "colour", "reason", "basket", "notes", "manual", "must_pass")
    scores, misses, silent, extra_flags, green = {n: [0, 0] for n in names}, [], [], [], 0

    for want in expected:
        draft, bad = drafts[want["id"]], []

        def check(name, good, **detail):
            scores[name][0] += bool(good)
            scores[name][1] += 1
            if not good:
                bad.append({"check": name, "id": want["id"], **detail})

        check("manual", draft.manual == want.get("reason"), want=want.get("reason"), got=draft.manual)
        got = [{"words": line.words, "line": line} for line in draft.lines if line.origin == "message"]
        pairs, missing, invented = pair_lines(want["lines"], got)
        for w in missing:
            for name in ("product", "quantity", "colour"):
                check(name, False, words=w["words"], got="no line")
            silent.append((want["id"], w["words"], "lost"))
        silent += [(want["id"], g["words"], "invented") for g in invented]
        for w, g in pairs:
            line = g["line"]
            check("product", line.sku == w["sku"], words=w["words"], want=w["sku"], got=line.sku)
            check("quantity", line.quantity == w["quantity"], words=w["words"], want=w["quantity"], got=line.quantity)
            check("colour", line.colour == w["colour"], words=w["words"], want=w["colour"], got=line.colour)
            if w.get("why"):
                check("reason", WHY.get(w["why"], w["why"]) in line.codes, words=w["words"], want=w["why"], got=sorted(line.codes))
            if line.colour == "green" and (line.sku, line.quantity) != (w["sku"], w["quantity"]):
                silent.append((want["id"], w["words"], "green and wrong"))
            if w["colour"] == "green":
                green += 1
                if line.colour != "green":
                    extra_flags.append((want["id"], w["words"], sorted(line.codes)))
        wanted = {(b["sku"], b["quantity"], b["colour"]) for b in want.get("basket_lines", [])}
        basket = {(line.sku, line.quantity, line.colour) for line in draft.lines if line.origin == "basket"}
        if wanted or basket:
            check("basket", basket == wanted, want=sorted(wanted - basket), got=sorted(basket - wanted, key=str))
            silent += [(want["id"], sku, "basket") for sku, _, colour in basket ^ wanted
                       if colour == "green" or sku not in {b[0] for b in basket}]
        blocking = {n for n in want["notes"] if n.startswith("confirm")}
        check("notes", {n.code for n in draft.notes if n.must_confirm} == blocking
              and ("customer note" not in want["notes"] or any(n.code == "customer note" for n in draft.notes)),
              want=want["notes"], got=[n.code for n in draft.notes])
        if want["must_pass"]:
            check("must_pass", not bad, got=[b["check"] for b in bad])
        misses += bad
    total = sum(len(x["lines"]) + len(x.get("basket_lines", [])) for x in expected)
    return {"scores": scores, "misses": misses, "lines": total, "silent": silent, "green_lines": green, "extra_flags": extra_flags}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    report = score_drafts(load("evals/expected.json"), saved_drafts())
    for name, (good, total) in report["scores"].items():
        print(f"{name:12} {good}/{total}")
    print(f"silent mistakes  {len(report['silent'])} of {report['lines']} lines", report["silent"])
    print(f"needless flags   {len(report['extra_flags'])} of {report['green_lines']} green lines", report["extra_flags"])
    for miss in report["misses"]:
        print("MISS", json.dumps(miss, ensure_ascii=False))

"""Compare answers with the answer key. Plain code, so that it can be tested without a model."""
from difflib import SequenceMatcher

from app.units import UNITS

CODE_OF = {word: code for code, (name, others) in UNITS.items() for word in (name, *others)}
SAME_WORDS = 0.6  # enough to say that two lines are about the same product, not that the words are right


def likeness(a: str, b: str) -> float:
    a, b = (" ".join(x.lower().split()) for x in (a, b))
    ratio = SequenceMatcher(None, a, b).ratio()
    return 0.9 + ratio / 10 if a and b and (a in b or b in a) else ratio


def plain(words: str) -> str:
    """The product words without what the reader may or may not keep: a leading ה, a leading של, end marks."""
    parts = words.lower().replace(",", " ").replace(".", " ").split()
    if len(parts) > 1 and parts[0] == "של":
        parts = parts[1:]
    if parts and parts[0].startswith("ה") and len(parts[0]) > 3:
        parts[0] = parts[0][1:]
    return " ".join(parts)


def pair_lines(wanted: list[dict], got: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Best matches first. Returns (pairs, missing, invented)."""
    options = sorted(((likeness(w["words"], g["words"]), -abs(i - j), i, j) for i, w in enumerate(wanted) for j, g in enumerate(got)), reverse=True)
    pairs, used_w, used_g = [], set(), set()
    for score, _, i, j in options:
        if score >= SAME_WORDS and i not in used_w and j not in used_g:
            pairs.append((wanted[i], got[j]))
            used_w.add(i)
            used_g.add(j)
    return pairs, [w for i, w in enumerate(wanted) if i not in used_w], [g for j, g in enumerate(got) if j not in used_g]


def unit_code(word: str | None) -> str | None:
    return None if word is None else CODE_OF.get(word, "other")


def score_candidates(expected: list[dict], answers: list[dict], offered) -> tuple[list[int], list[dict]]:
    """Is the right product among those that code offers? offered(line) -> SKUs, for a line of the reader's answer."""
    count, misses = [0, 0], []
    for want, row in zip(expected, answers, strict=True):
        got = [g for g in (row["answer"] or {"lines": []})["lines"] if g["action"] == "add"]
        pairs, missing, _ = pair_lines([{**w} for w in want["lines"]], got)
        for w, g in pairs + [(w, None) for w in missing]:
            right = set(w.get("candidates") or [w["sku"] or w.get("inactive_sku")]) - {None}
            if not right:
                continue  # not in the catalogue: nothing can be offered
            good = g is not None and right <= set(offered(g))
            count[0] += good
            count[1] += 1
            if not good:
                misses.append({"check": "right_product_offered", "id": want["id"], "words": w["words"], "want": sorted(right)})
    return count, misses


def score_chooser(expected: list[dict], chosen: dict[str, list[tuple[dict, list[str]]]]) -> dict:
    """chosen: message id -> (line of the reader's answer, plausible SKUs)."""
    names = ("right_products", "several_when_unclear", "nothing_when_unknown", "no_wrong_single", "right_one_included", "must_pass")
    scores, misses = {n: [0, 0] for n in names}, []
    for want in expected:
        plausible = {id(line): skus for line, skus in chosen[want["id"]]}
        pairs, missing, _ = pair_lines(want["lines"], [line for line, _ in chosen[want["id"]]])
        for w, g in pairs + [(w, None) for w in missing]:
            right = set(w.get("candidates") or [w["sku"] or w.get("inactive_sku")]) - {None}
            got = None if g is None else plausible[id(g)]
            checks = {"right_products": got is not None and set(got) == right,
                      "no_wrong_single": got is not None and (len(got) != 1 or set(got) == right)}
            if right:  # an empty answer is safe: the line turns red
                checks["right_one_included"] = got is not None and (not got or bool(right & set(got)))
            if len(right) > 1:
                checks["several_when_unclear"] = got is not None and len(got) > 1
            if not right:
                checks["nothing_when_unknown"] = got == []
            if want["must_pass"]:
                checks["must_pass"] = all(good for name, good in checks.items() if name != "right_products")
            for name, good in checks.items():
                scores[name][0] += good
                scores[name][1] += 1
                if not good:
                    misses.append({"check": name, "id": want["id"], "words": w["words"], "want": sorted(right), "got": got})
    good, total = scores["must_pass"]
    return {"scores": scores, "must_pass_ok": good == total, "misses": misses}


def score_reader(expected: list[dict], answers: list[dict], texts: dict[str, str]) -> dict:
    """texts: message id -> message. A failed message fails each of its checks."""
    names = ("kind", "usual", "action", "words", "quantity", "unit", "no_invented_lines", "words_from_message", "note_kept", "must_pass_kind")
    scores, misses = {n: [0, 0] for n in names}, []

    def check(name, good, **detail):
        scores[name][0] += bool(good)
        scores[name][1] += 1
        if not good:
            misses.append({"check": name, **detail})

    for want, row in zip(expected, answers, strict=True):
        assert want["id"] == row["id"]
        got, mid = row["answer"], want["id"]
        if got is None:  # no answer fails every check of this message
            got = {"kind": row["problem"], "usual": None, "lines": [], "remarks": [], "needs_reply": None}
        check("kind", got["kind"] == want["message_kind"], id=mid, want=want["message_kind"], got=got["kind"])
        if want["must_pass"]:
            check("must_pass_kind", got["kind"] == want["message_kind"], id=mid, want=want["message_kind"], got=got["kind"])
        check("usual", got["usual"] == want["usual"], id=mid, want=want["usual"], got=got["usual"])
        notes = " ".join([got["needs_reply"] or "", *got["remarks"]]).strip()
        if want["message_kind"] != "order" or "customer note" in want["notes"]:
            check("note_kept", notes and all(part in notes for part in want.get("keep", [])), id=mid, want=want.get("keep"), got=notes)
        if want["message_kind"] != "order":
            check("note_kept", got["needs_reply"], id=mid, want="needs_reply", got=got["needs_reply"])
        lines = [{**line, "action": "add"} for line in want["lines"]] + [
            {**line, "action": "remove", "said_quantity": None, "said_unit": None} for line in want["remove"]]
        pairs, missing, invented = pair_lines(lines, got["lines"])
        for line in missing:
            for name in ("words", "action") + (("quantity", "unit") if line["action"] == "add" else ()):
                check(name, False, id=mid, words=line["words"], want="a line", got=None)
        for w, g in pairs:
            check("words", plain(w["words"]) == plain(g["words"]), id=mid, want=w["words"], got=g["words"])
            check("action", g["action"] == w["action"], id=mid, words=w["words"], want=w["action"], got=g["action"])
            if w["action"] == "remove" and g["quantity"] is None and g["unit"] is None:
                continue  # nothing was asked, so nothing is counted
            check("quantity", g["quantity"] == w["said_quantity"], id=mid, words=w["words"], want=w["said_quantity"], got=g["quantity"])
            check("unit", g["unit"] == unit_code(w["said_unit"]), id=mid, words=w["words"], want=unit_code(w["said_unit"]), got=g["unit"])
        for g in got["lines"]:
            check("words_from_message", g["words"].lower() in " ".join(texts[mid].lower().split()), id=mid, got=g["words"])
        check("no_invented_lines", not invented, id=mid, got=[g["words"] for g in invented])
    good, total = scores["must_pass_kind"]
    return {"scores": scores, "must_pass_ok": good == total, "misses": misses}

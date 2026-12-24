"""Compare answers with the answer key. Plain code, so that it can be tested without a model."""
from difflib import SequenceMatcher

from app.units import UNITS

CODE_OF = {word: code for code, (name, others) in UNITS.items() for word in (name, *others)}
SAME_WORDS = 0.6


def likeness(a: str, b: str) -> float:
    a, b = (" ".join(x.lower().split()) for x in (a, b))
    ratio = SequenceMatcher(None, a, b).ratio()
    return 0.9 + ratio / 10 if a and b and (a in b or b in a) else ratio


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


def score_reader(expected: list[dict], answers: list[dict]) -> dict:
    names = ("kind", "usual", "action", "words", "quantity", "unit", "no_invented_lines", "remark_kept", "must_pass_kind")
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
            got = {"kind": row["problem"], "usual": None, "lines": [], "remarks": []}
        check("kind", got["kind"] == want["message_kind"], id=mid, want=want["message_kind"], got=got["kind"])
        if want["must_pass"]:
            check("must_pass_kind", got["kind"] == want["message_kind"], id=mid, want=want["message_kind"], got=got["kind"])
        check("usual", got["usual"] == want["usual"], id=mid, want=want["usual"], got=got["usual"])
        if "customer note" in want["notes"]:
            check("remark_kept", got["remarks"], id=mid, want="a remark", got=got["remarks"])
        lines = [{**line, "action": "add"} for line in want["lines"]] + [
            {**line, "action": "remove", "said_quantity": None, "said_unit": None} for line in want["remove"]]
        pairs, missing, invented = pair_lines(lines, got["lines"])
        for line in missing:
            check("words", False, id=mid, want=line["words"], got=None)
        for w, g in pairs:
            check("words", True)
            check("action", g["action"] == w["action"], id=mid, words=w["words"], want=w["action"], got=g["action"])
            check("quantity", g["quantity"] == w["said_quantity"], id=mid, words=w["words"], want=w["said_quantity"], got=g["quantity"])
            check("unit", g["unit"] == unit_code(w["said_unit"]), id=mid, words=w["words"], want=unit_code(w["said_unit"]), got=g["unit"])
        check("no_invented_lines", not invented, id=mid, got=[g["words"] for g in invented])
    good, total = scores["must_pass_kind"]
    return {"scores": scores, "must_pass_ok": good == total, "misses": misses}

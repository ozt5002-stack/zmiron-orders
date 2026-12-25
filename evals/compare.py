"""The three models side by side, against the targets of spec section 12.  python -m evals.compare   (free, uses saved answers)"""
import sys

from evals.draft import saved_drafts, score_drafts
from evals.run import latest, load, percentile, saved

MODELS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
MAX_SECONDS = 15  # for 95% of the text messages (T-16)


def compare(model: str) -> dict[str, tuple[str, bool]]:
    """check -> (result, meets the target)"""
    draft = score_drafts(load("evals/expected.json"), saved_drafts(model))
    chooser = latest("chooser", model=model)
    runs = [saved(chooser["run"]["reader_answers"]), chooser]
    good, total = latest("reader", "fresh", model)["scores"]["must_pass_kind"]
    fresh = (f"{good}/{total}", good == total)
    seconds: dict[str, float] = {}
    for run in runs:
        for answer in run["answers"]:
            seconds[answer["id"]] = seconds.get(answer["id"], 0) + answer["seconds"]
    slow = percentile(list(seconds.values()), 0.95)
    cost = sum(run["run"]["cost_usd"] for run in runs) / len(seconds)

    def share(name, target):
        good, total = draft["scores"][name]
        return f"{good}/{total}", good / total >= target

    return {
        "Product (at least 90%)": share("product", 0.9),
        "Quantity (at least 95%)": share("quantity", 0.95),
        "Silent mistakes (at most 2%)": (f"{len(draft['silent'])} of {draft['lines']}", len(draft["silent"]) <= 0.02 * draft["lines"]),
        "Needless flags (at most 20%)": (f"{len(draft['extra_flags'])} of {draft['green_lines']}", len(draft["extra_flags"]) <= 0.2 * draft["green_lines"]),
        "Must-pass messages (100%)": share("must_pass", 1),
        "Must-pass, 25 fresh messages, first step only (100%)": fresh,
        "Seconds for 95% of messages (at most 15)": (f"{slow:.1f}", slow <= MAX_SECONDS),
        "USD per 1,000 messages": (f"{1000 * cost:.2f}", True),
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    results = {model: compare(model) for model in MODELS}
    print("| Check (target) |", " | ".join(MODELS), "|\n|---" + "|---" * len(MODELS) + "|")
    for check in results[MODELS[0]]:
        print(f"| {check} |", " | ".join(text + ("" if good else " **missed**") for text, good in (results[m][check] for m in MODELS)), "|")
    print("Cheapest that meets every target:", next((m for m in MODELS if all(good for _, good in results[m].values())), "none"))

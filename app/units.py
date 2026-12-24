"""Words for the same unit (R-16). The table in qa/business-rules.md is the source; a test compares them."""

UNITS = {  # code -> (unit in the catalogue, other accepted words)
    "crate": ("ארגז", ("קרטון", "كرتونة", "كرتون", "صندوق", "ящик", "коробка")),
    "kg": ('ק"ג', ("קילו", "קילוגרם", "كيلو", "кг", "кило")),
    "sack": ("שק", ("كيس", "мешок")),
    "bucket": ("דלי", ("سطل", "ведро")),
    "tin": ("פח", ("تنكة", "банка")),
    "piece": ("יחידה", ("יח'", "חתיכה", "צרור", "ראש", "בקבוק", "צנצנת", "שקית", "חבילה", "حبة", "штука", "шт")),
}


def table() -> str:
    """The table as text for the prompt."""
    return "\n".join(f"- {code}: {', '.join((name, *others))}" for code, (name, others) in UNITS.items())

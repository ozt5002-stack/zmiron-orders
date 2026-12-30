"""Is the quantity that the model read really in the message (R-22)? Code only, no model.

The number words are the table in qa/business-rules.md; a test compares them.
A run of number words can often be read in two ways ("2 וחצי" is 2.5, or 2 of one thing and half of the next).
The joined reading is used, unless another one gives every number in the message a line of its own.
"""
import re
from collections import Counter
from dataclasses import dataclass

from app.matcher import normal
from app.units import UNITS

NUMBER_WORDS = {  # as in the table, without the pairs below
    0.25: "רבע, ربع, четверть",
    0.5: "חצי, מחצית, نص, نصف, пол, половина, полкило",
    1: "אחד, אחת, واحد, واحدة, один, одна, одно, одну",
    1.5: "полтора, полторы",
    2: "שניים, שתיים, שתים, שני, שתי, זוג, اثنين, اتنين, اثنان, ثنتين, два, две, двух, пара, пару",
    3: "שלוש, שלושה, שלושת, ثلاثة, ثلاث, تلاتة, تلات, три",
    4: "ארבע, ארבעה, ארבעת, اربعة, أربعة, اربع, أربع, четыре",
    5: "חמש, חמישה, חמשה, חמשת, خمسة, خمس, пять",
    6: "שש, שישה, ששה, ששת, ستة, ست, шесть",
    7: "שבע, שבעה, שבעת, سبعة, سبع, семь",
    8: "שמונה, שמונת, ثمانية, ثمان, تمانية, восемь",
    9: "תשע, תשעה, תשעת, تسعة, تسع, девять",
    10: "עשר, עשרה, עשרת, عشرة, عشر, десять",
    11: "одиннадцать",
    12: "תריסר, двенадцать",
    13: "тринадцать",
    14: "четырнадцать",
    15: "пятнадцать",
    16: "шестнадцать",
    17: "семнадцать",
    18: "восемнадцать",
    19: "девятнадцать",
    20: "עשרים, عشرين, двадцать",
    30: "שלושים, ثلاثين, тридцать",
    40: "ארבעים, اربعين, أربعين, сорок",
    50: "חמישים, خمسين, пятьдесят",
    60: "שישים, ستين, шестьдесят",
    70: "שבעים, سبعين, семьдесят",
    80: "שמונים, ثمانين, восемьдесят",
    90: "תשעים, تسعين, девяносто",
    100: "מאה, مية, مئة, сто",
}
PAIRS = "שקיים, سطلين, كيلوين, كيسين, صندوقين, كرتونتين, حبتين"  # two of a unit, in one word
MORE_UNITS = ("ארגזים ארגזי קרטונים קרטוני קילוגרמים שקים שקי דליים דליי פחים פחי יחידות יחידת חתיכות חתיכת צרורות ראשים ראשי"
              " בקבוקים בקבוקי צנצנות שקיות חבילות חבילת كراتين صناديق كيلوات اكياس أكياس سطول تنكات حبات"
              " ящика ящики ящиков коробки коробку коробок килограмм килограмма мешка мешки мешков ведра вёдра ведер вёдер"
              " банки банку банок штуки штуку штук")  # plural and "of" forms of the words in app/units.py

WORDS = {normal(word): float(value) for value, words in [*NUMBER_WORDS.items(), (2, PAIRS)] for word in words.split(", ")}
UNIT_WORDS = {normal(word) for name, others in UNITS.values() for word in (name, *others)} | {normal(word) for word in MORE_UNITS.split()}
PREFIXES = "ובלכو"
AND = ("ו", "و")
HALVES = {normal(word) for word in ("חצי", "מחצית", "نص", "نصف")}
TEN = {normal("עשר"), normal("עשרה")}
TEEN_ONLY = {normal("שנים"): 2.0}  # a number in "שנים עשר", and "years" when it is alone
MAX_READINGS = 50  # more ways than this to read one message are not tried

HEBREW, ARABIC, RUSSIAN = "\u05d0-\u05ea", "\u0600-\u06ff", "\u0400-\u04ff"
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٪", "0123456789.%")
PERCENT = ("%", "אחוז", "процент")


@dataclass(frozen=True)
class Asked:
    """One line of the reading that has a quantity."""
    quantity: float
    has_unit: bool


def split(text: str) -> list[str]:
    """The words and numbers of a text. "2,5" is 2.5, "1,000" is 1000, "½" is 0.5."""
    text = text.translate(DIGITS)
    text = re.sub(r"(?<![\d.,])(\d{1,3})((?:,\d{3})+)(?![\d,])", lambda m: m[1] + m[2].replace(",", ""), text)
    text = re.sub(r"(?<![\d.,])(\d+),(\d{1,2})(?![\d,])", r"\1.\2", text)
    text = re.sub(r"(?<![\d/])1/2(?![\d/])", " 0.5 ", text)
    text = re.sub(r"(?<![\d.])(\d+)½", r"\1.5 ", text).replace("½", " 0.5 ")
    return re.findall(r"\d+(?:\.\d+)?|%|[^\W\d]+", normal(text))


def is_script(token: str, letters: str) -> bool:
    return re.match(f"[{letters}]", token) is not None


def word_value(token: str) -> float | None:
    if token in WORDS:
        return WORDS[token]
    return WORDS.get(token[1:]) if token[:1] in PREFIXES else None


def is_unit(token: str) -> bool:
    return token in UNIT_WORDS or (token[:1] in PREFIXES and token[1:] in UNIT_WORDS)


def after_and(token: str) -> float | None:
    return WORDS.get(token[1:]) if token.startswith(AND) else None


def small(tokens: list[str], i: int) -> dict[int, float]:
    """Every whole number below 100, in words, that starts at i: where it ends -> its value."""
    found, first = {}, word_value(tokens[i])
    following = tokens[i + 1] if i + 1 < len(tokens) else ""
    if first is not None and first >= 1 and first < 100:
        found[i + 1] = first
        ones, tens = first in range(1, 10), first in range(20, 100, 10)
        joined = after_and(following)
        if tens and is_script(tokens[i], HEBREW) and joined in range(1, 10):
            found[i + 2] = first + joined
        if tens and is_script(tokens[i], RUSSIAN) and WORDS.get(following) in range(1, 10):
            found[i + 2] = first + WORDS[following]
        if ones and is_script(tokens[i], ARABIC) and joined in range(20, 100, 10):
            found[i + 2] = first + joined
    teen = TEEN_ONLY.get(tokens[i], TEEN_ONLY.get(tokens[i][1:]) if tokens[i][:1] in PREFIXES else None) or first
    if teen in range(1, 10) and is_script(tokens[i], HEBREW) and following in TEN:
        found[i + 2] = teen + 10
    return found


def half(tokens: list[str], i: int) -> int | None:
    """Where "וחצי", "ونص" or "с половиной" ends, when it stands at i."""
    if i < len(tokens) and tokens[i].startswith(AND) and tokens[i][1:] in HALVES:
        return i + 1
    return i + 2 if tokens[i:i + 2] == ["с", "половиной"] else None


def pieces(tokens: list[str], i: int) -> dict[int, float]:
    """Every number that can start at i: where it ends -> its value."""
    if not tokens[i]:
        return {}
    if tokens[i][0].isdecimal():  # "²" and "①" are digits for Python, but not numbers
        found = {i + 1: float(tokens[i])}
    else:
        found = small(tokens, i)
        if word_value(tokens[i]) is not None:
            found[i + 1] = word_value(tokens[i])
        if word_value(tokens[i]) == 100 and i + 1 < len(tokens) and tokens[i + 1]:
            found |= {end: 100 + value for end, value in small(tokens, i + 1).items() if value.is_integer()}
    for end, value in list(found.items()):
        if value.is_integer():
            after = half(tokens, end) or (half(tokens, end + 1) if end < len(tokens) and is_unit(tokens[end]) else None)
            if after:
                found[after] = value + 0.5
    if is_unit(tokens[i]) and not found and half(tokens, i + 1):
        found[half(tokens, i + 1)] = 1.5
    if tokens[i] == "с" and half(tokens, i):
        found[i + 2] = 0.5
    return found


def apart(tokens: list[str], start: int, end: int) -> list[tuple[float, ...]]:
    """Every way to read tokens[start:end] as numbers that stand side by side. The words left over in it are units."""
    if start >= end:
        return [()]
    found = {stop: value for stop, value in pieces(tokens, start).items() if stop <= end}
    if start and is_unit(tokens[start]) and pieces(tokens, start - 1):  # it belongs to the number before it
        return apart(tokens, start + 1, end)
    ways = [(value, *rest) for stop, value in found.items() for rest in apart(tokens, stop, end)]
    if is_unit(tokens[start]):  # "קילו" in "קילו וחצי" is 1
        ways += [(1.0, *rest) for rest in apart(tokens, start + 1, end)]
    return ways


def numbers(tokens: list[str]) -> list[list[tuple[float, ...]]]:
    """For each run of number words: the ways to read it, the joined one first. Percentages are not numbers here."""
    runs, i = [], 0
    while i < len(tokens):
        found = pieces(tokens, i)
        if not found:
            i += 1
            continue
        end = max(found)
        percent = end < len(tokens) and tokens[end].startswith(PERCENT)
        sign_first = i > 0 and tokens[i - 1] == "%" and not (i > 1 and tokens[i - 2][:1].isdecimal())  # "%5", but not "5% 3"
        if not percent and not sign_first:
            joined = (found[end],)
            runs.append([joined, *(way for way in dict.fromkeys(apart(tokens, i, end)) if way != joined)])
        i = end
    return runs


def without(tokens: list[str], texts: list[str]) -> tuple[list[str], list[str]]:
    """The tokens with these texts blanked out, wherever they stand, and the texts that were not found."""
    left, missing = list(tokens), []
    for text in texts:
        words, found = split(text), False
        if not words:
            continue
        for i in range(len(tokens) - len(words) + 1):
            first = tokens[i] == words[0] or (not words[0][0].isdecimal() and tokens[i][1:] == words[0])  # "והקולה 1.5"
            if first and tokens[i + 1:i + len(words)] == words[1:]:
                left[i:i + len(words)], found = [""] * len(words), True
        if not found:
            missing.append(text)
    return left, missing


def not_in_message(asked: list[Asked], text: str, not_quantities: list[str]) -> list[bool]:
    """For each line: must the clerk check its quantity? not_quantities: product words, remarks, the part that needs a reply."""
    tokens, missing = without(split(text), not_quantities)
    runs = numbers(tokens)
    for run in (run for other in missing for run in numbers(split(other))):  # the model wrote it in its own words
        same = next((r for r in runs if r[0] == run[0]), None)
        if same:
            runs.remove(same)
    need = Counter(float(line.quantity) for line in asked)

    written = choose(runs, need)
    left_over = bool(written - need)
    bare = sum(line.quantity == 1 and not line.has_unit for line in asked)
    marks = []
    for line in asked:
        if line.quantity != 1:
            marks.append(need[line.quantity] > written[line.quantity])
        elif not line.has_unit:
            marks.append(bare > written[1])
        else:
            marks.append(need[1] > written[1] and left_over)
    return marks


def choose(runs: list[list[tuple[float, ...]]], need: Counter) -> Counter:
    """The numbers of the message. Words are read apart only when that leaves no number without a line."""
    joined = Counter(run[0][0] for run in runs)
    if not joined - need:
        return joined
    states = {(): Counter()}  # the numbers so far -> the same as a counter; every one of them has a line
    for run in runs:
        following = {}
        for so_far in states.values():
            for way in run:
                taken = so_far + Counter(way)
                if not taken - need and len(following) < MAX_READINGS:
                    following[tuple(sorted(taken.items()))] = taken
        states = following
    return max(states.values(), key=lambda taken: taken.total(), default=joined)

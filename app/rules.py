"""Build the draft and colour every line (R-04 to R-08, R-12 to R-14, R-16, R-22). Pure functions, no model, no database.

The model says what the customer may have meant; only this file decides what is green.
"""
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from app.basket import PastOrder, in_window, usual_basket
from app.chooser import Choice
from app.matcher import Catalogue, Match, Product, find_in_basket, normal
from app.quantities import Asked, not_in_message
from app.reader import Reading, ReadLine
from app.units import UNITS

GREEN, YELLOW, RED = "green", "yellow", "red"
TIMES_LARGEST = 3
NEAR = timedelta(hours=2)
MAX_SUGGESTIONS = 8
# Container words that the reader may leave inside the product words. The first group counts as "יחידה" (R-16).
PIECES = r"בקבוק|בקבוקי|בקבוקים|צנצנת|צנצנות|חבילה|חבילת|חבילות|שקית|שקיות"
CONTAINERS = re.compile(rf"^(?:(?P<piece>{PIECES})|פחית|פחיות|מארז|מארזי|מארזים|שישייה|שישיית|שישיות)\s")

TEXT = {  # code -> (colour, what the clerk reads)
    "not in the catalogue": (RED, "לא נמצא בקטלוג"),
    "several products": (RED, "כמה אפשרויות, צריך לבחור"),
    "one bought in 90 days": (YELLOW, "כמה אפשרויות, הוצע מה שהלקוח קנה לאחרונה"),
    "inactive": (RED, "המוצר לא פעיל"),
    "unit differs": (RED, "היחידה שונה מהקטלוג"),
    "quantity missing": (RED, "חסרה כמות"),
    "usual quantity proposed": (YELLOW, "חסרה כמות, הוצעה הכמות הרגילה"),
    "bad quantity": (RED, "כמות לא תקינה"),
    "more than 3x": (YELLOW, "כמות חריגה ללקוח הזה"),
    "new to this customer": (YELLOW, "מוצר חדש ללקוח הזה"),
    "usual plus": (YELLOW, "{usual} רגיל + {added}"),
    "usual not added": (YELLOW, "הכמות הרגילה היא {usual}, והיא לא חוברה"),
    "remove some": (YELLOW, "ביקשו להוריד {removed} מתוך {usual}"),
    "invented removal": (YELLOW, "אולי ביקשו להוריד, אבל המילים לא נמצאו בהודעה"),
    "maybe removed": (YELLOW, "ביקשו להוריד, לא ברור איזה מוצר"),
    "not in the message": (YELLOW, "המילים לא נמצאו בהודעה"),
    "quantity not in the message": (YELLOW, "הכמות לא נמצאה בהודעה"),
    "twice": (YELLOW, "המוצר מופיע פעמיים"),
    "from history": (GREEN, "הושלם מהיסטוריה"),
}
WORST = {GREEN: 0, YELLOW: 1, RED: 2}


@dataclass(frozen=True)
class Line:
    words: str
    sku: str | None
    quantity: float | None
    origin: str  # "message" or "basket"
    why: tuple[tuple[str, str], ...] = ()  # (code, text for the clerk)
    candidates: tuple[str, ...] = ()       # what the clerk is offered
    said_unit: str | None = None           # unit code; checked again when the clerk picks a product
    said_quantity: float | None = None     # what the customer asked of this product alone; it may move to another product

    @property
    def colour(self) -> str:
        return max((TEXT[code][0] for code, _ in self.why), key=WORST.get, default=GREEN)

    @property
    def codes(self) -> set[str]:
        return {code for code, _ in self.why}

    def because(self, code: str, **values) -> "Line":
        reason = (code, TEXT[code][1].format(**values))
        return self if reason in self.why else replace(self, why=(*self.why, reason))


@dataclass(frozen=True)
class Note:
    code: str
    text: str
    must_confirm: bool


@dataclass(frozen=True)
class Draft:
    lines: tuple[Line, ...] = ()
    notes: tuple[Note, ...] = ()
    manual: str | None = None  # set: no draft, a clerk handles the message, and this is why


@dataclass(frozen=True)
class Customer:
    """What the rules need to know about a known customer, computed once for each message."""
    basket: dict[str, float] = field(default_factory=dict)
    largest: dict[str, float] = field(default_factory=dict)  # sku -> largest quantity in the last 90 days


def know_customer(orders: list[PastOrder], at: datetime) -> Customer:
    largest: dict[str, float] = {}
    for order in in_window(orders, at):
        for sku, quantity in order.lines.items():
            largest[sku] = max(quantity, largest.get(sku, 0))
    return Customer(usual_basket(orders, at), largest)


def is_near(a: datetime, b: datetime) -> bool:
    """R-10: two messages of one customer within 2 hours, exactly 2:00 included."""
    return abs(a.astimezone(timezone.utc) - b.astimezone(timezone.utc)) <= NEAR  # true also when the clock changes


def near_note(state: str) -> Note:
    more = {"open": "", "approved": ", וההזמנה שלה כבר אושרה", "typed": ", והיא כבר הוקלדה ב-Priority"}[state]
    return Note("confirm: another message", "יש הודעה נוספת מהלקוח" + more, True)


TYPED_BEFORE = "ההודעה סומנה כהוקלדה ידנית על ידי "


def typed_before(clerk: str) -> Note:
    """R-21: the message was put back, but the order may be in Priority already."""
    return Note("confirm: typed before", f"{TYPED_BEFORE}{clerk}. לוודא שההזמנה לא ב-Priority", True)


def number(value: float) -> str:
    return f"{value:g}"


def quantity_ok(quantity: float, unit: str) -> bool:
    """R-05: whole numbers from 1; products sold by the kilogram also allow halves."""
    step = 0.5 if unit == UNITS["kg"][0] else 1
    return quantity >= step and (quantity / step).is_integer()


def suggestions(catalogue: Catalogue, product: Product) -> tuple[str, ...]:
    return tuple(p.sku for p in catalogue.products.values() if p.active and p.category == product.category)[:MAX_SUGGESTIONS]


def pick_product(catalogue: Catalogue, read: ReadLine, choice: Choice, customer: Customer | None) -> Line:
    line, plausible = Line(read.words, None, None, "message"), choice.plausible
    if choice.unanswered:  # nobody judged these candidates, so none of them may be proposed
        return replace(line, candidates=tuple(s for s in plausible if catalogue.products[s].active)).because("several products")
    active = tuple(s for s in plausible if catalogue.products[s].active)
    inactive = [s for s in plausible if not catalogue.products[s].active]
    if not plausible:
        return line.because("not in the catalogue")
    if inactive and len(active) < 2:
        return replace(line, candidates=active or suggestions(catalogue, catalogue.products[inactive[0]])).because("inactive")
    if len(active) == 1:
        return replace(line, sku=active[0])
    bought = [s for s in active if customer and s in customer.largest]
    line = replace(line, candidates=active)
    if len(bought) == 1:
        return replace(line, sku=bought[0]).because("one bought in 90 days")
    return line.because("several products")


def container_unit(words: str, products: list[Product]) -> str | None:
    """ "פחיות קולה" says a unit, "שקיות אשפה" does not: there the container is the product's own name."""
    said = normal(words)
    found = CONTAINERS.match(said)
    if not found or any(CONTAINERS.match(normal(p.name)) and normal(p.name)[:3] == said[:3] for p in products):
        return None
    return "piece" if found["piece"] else "other"


def set_quantity(line: Line, read: ReadLine, product: Product | None, customer: Customer | None, products: list[Product]) -> Line:
    """products: all that the words may mean."""
    unit = read.unit or container_unit(read.words, products)
    line = replace(line, said_unit=unit, said_quantity=read.quantity)
    if product is None:  # quantity and unit are checked when there is a product to check them against
        return line.because("quantity missing") if read.quantity is None else replace(line, quantity=read.quantity)
    if unit is not None and (unit == "other" or UNITS[unit][0] != product.unit):
        return line.because("unit differs")
    if read.quantity is None:
        usual = customer.basket.get(product.sku) if customer else None
        if usual is None:
            return line.because("quantity missing")
        return replace(line, quantity=usual).because("usual quantity proposed")
    if not quantity_ok(read.quantity, product.unit):
        return line.because("bad quantity")
    return replace(line, quantity=read.quantity)


def flag_unusual(line: Line, customer: Customer | None) -> Line:
    if customer is None or line.sku is None:
        return line
    largest = customer.largest.get(line.sku)
    if largest is None:
        return line.because("new to this customer")
    if line.quantity is not None and line.quantity > TIMES_LARGEST * largest:
        return line.because("more than 3x")
    return line


def flag_twice(line: Line, lines: list[Line], customer: Customer | None) -> Line:
    same = [other for other in lines if line.sku and other.sku == line.sku]
    if len(same) < 2:
        return line
    largest = customer.largest.get(line.sku) if customer else None
    if largest is not None and sum(other.quantity or 0 for other in same) > TIMES_LARGEST * largest:
        line = line.because("more than 3x")
    return line.because("twice")


def flag_quantities(lines: list[Line], reading: Reading, text: str) -> list[Line]:
    """R-22. lines: one for each "add" line of the reading, in order. A number to take off is used up by its own line."""
    adds = [read for read in reading.lines if read.action == "add"]
    asked = [(i, Asked(read.quantity, line.said_unit is not None)) for i, (line, read) in enumerate(zip(lines, adds, strict=True))
             if read.quantity is not None]
    removed = [Asked(read.quantity, read.unit is not None) for read in reading.lines if read.action == "remove" and read.quantity is not None]
    others = [read.words for read in reading.lines] + reading.remarks + [reading.needs_reply or ""]
    marks = not_in_message([a for _, a in asked] + removed, text, others)
    lost = {i for (i, _), mark in zip(asked, marks) if mark}
    return [line.because("quantity not in the message") if i in lost else line for i, line in enumerate(lines)]


def without_twin(colour: str, reason: str, quantity: float | None, largest: float | None) -> tuple[str, str | None]:
    """The other line of the same product is gone: what is still true about this one, from the texts that were saved."""
    left = [text for text in reason.split(" · ") if text not in (TEXT["twice"][1], TEXT["more than 3x"][1])]
    if largest is not None and quantity is not None and quantity > TIMES_LARGEST * largest:
        left.append(TEXT["more than 3x"][1])
    known = {text: c for c, text in TEXT.values()}
    return max((known.get(text, colour) for text in left), key=WORST.get, default=GREEN), " · ".join(left) or None


def build(reading: Reading, adds: list[tuple[ReadLine, Match, Choice]], text: str, catalogue: Catalogue,
          customer: Customer | None, near: tuple[str, ...] = (), nicknames: dict[str, str] | None = None) -> Draft:
    """adds: every "add" line of the reading, in order. customer: None while the clerk has not chosen one (R-02).

    near: "open", "approved", "typed" or several, the states of other messages of this customer within 2 hours (R-10).
    """
    if reading.kind == "not_order":
        return Draft(manual="not an order")
    if reading.usual and customer and not customer.basket:
        return Draft(manual="no usual basket")

    basket = dict(customer.basket) if reading.usual and customer else {}
    notes = [Note("customer note", f"הערה מהלקוח: {remark}", False) for remark in reading.remarks]
    if reading.needs_reply:
        notes.append(Note("confirm: rest of the message", reading.needs_reply, True))
    elif reading.kind == "mixed":  # the model did not say what the rest is
        notes.append(Note("confirm: rest of the message", "בהודעה יש גם משהו שהוא לא הזמנה. צריך לקרוא אותה", True))
    notes += [near_note(state) for state in near]
    if reading.usual and customer is None:
        notes.append(Note("usual waits for customer", 'ביקשו "כרגיל". הסל יושלם אחרי בחירת לקוח', False))

    said = f" {normal(text)} "
    asked: dict[str, list[tuple[str, dict]]] = {}  # basket product -> why the clerk must look at it
    for read in reading.lines:
        if read.action != "remove":
            continue
        found = find_in_basket(catalogue, read.words, read.hebrew, set(basket), nicknames)
        if normal(read.words) not in said:
            reasons = [("invented removal", {})]
        elif read.quantity is not None:  # "תוריד שק אחד" is not "בלי"
            unit = "" if read.unit is None else " (יחידה אחרת)" if read.unit == "other" else f" {UNITS[read.unit][0]}"
            reasons = [("remove some", {"removed": number(read.quantity) + unit})]
            if len(found.skus) > 1:
                reasons.append(("maybe removed", {}))
        elif not found.sure or len(found.skus) != 1:
            reasons = [("maybe removed", {})]
        else:
            del basket[found.skus[0]]
            notes.append(Note("removed", f"הורד מהסל: {catalogue.products[found.skus[0]].name}", False))
            continue
        for sku in found.skus:
            asked.setdefault(sku, []).extend(reasons)
        if not found.skus:
            what = "ביקשו להוריד מוצר שלא בסל" if customer else "ביקשו להוריד"
            notes.append(Note("confirm: not in basket", f"{what}: {read.words}", True))

    lines: list[Line] = []
    for read, match, choice in adds:
        line = pick_product(catalogue, read, choice, customer)
        product = catalogue.products[line.sku] if line.sku else None
        line = set_quantity(line, read, product, customer, [catalogue.products[s] for s in choice.plausible])
        if line.sku in basket:
            usual = basket.pop(line.sku)
            if line.quantity is None:
                line = line.because("usual not added", usual=number(usual))
            elif read.quantity is not None:
                line = replace(line, quantity=usual + line.quantity, said_quantity=None).because(
                    "usual plus", usual=number(usual), added=number(read.quantity))
            for code, values in asked.get(line.sku, []):
                line = line.because(code, **values, usual=f"{number(usual)} {product.unit}")
        line = flag_unusual(line, customer)
        if "new to this customer" in line.codes and not line.candidates and not match.from_nickname:
            line = replace(line, candidates=match.candidates)  # perhaps a relative that they do buy
        if not normal(read.words) or normal(read.words) not in said:
            line = line.because("not in the message")
        lines.append(line)
    lines = flag_quantities(lines, reading, text)
    lines = [flag_twice(line, lines, customer) for line in lines]

    for sku, quantity in basket.items():
        product = catalogue.products[sku]
        line = Line(product.name, sku, quantity, "basket").because("from history")
        if not product.active:
            line = replace(line, sku=None, candidates=suggestions(catalogue, product)).because("inactive")
        for code, values in asked.get(sku, []):
            line = line.because(code, **values, usual=f"{number(quantity)} {product.unit}")
        lines.append(line)

    if not lines and customer:
        return Draft(manual="nothing to order")
    return Draft(tuple(lines), tuple(notes))

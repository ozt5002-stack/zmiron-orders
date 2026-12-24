"""Build the draft and colour every line (R-04 to R-08, R-12 to R-14, R-16). Pure functions, no model, no database.

The model says what the customer may have meant; only this file decides what is green.
"""
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from app.basket import PastOrder, in_window, usual_basket
from app.chooser import Choice
from app.matcher import Catalogue, Match, Product, find_in_basket, normal
from app.reader import Reading, ReadLine
from app.units import UNITS

GREEN, YELLOW, RED = "green", "yellow", "red"
TIMES_LARGEST = 3
NEAR = timedelta(hours=2)
MAX_SUGGESTIONS = 8
# Container words that the reader may leave inside the product words. They are not a unit of the catalogue.
CONTAINERS = re.compile(r"^(פחית|פחיות|בקבוק|בקבוקי|בקבוקים|צנצנת|צנצנות|חבילה|חבילת|חבילות|שקית|שקיות|מארז|מארזי|מארזים|שישייה|שישיית|שישיות)\s")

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
    "maybe removed": (YELLOW, "ביקשו להוריד, לא ברור איזה מוצר"),
    "not in the message": (YELLOW, "המילים לא נמצאו בהודעה"),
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

    @property
    def colour(self) -> str:
        return max((TEXT[code][0] for code, _ in self.why), key=WORST.get, default=GREEN)

    @property
    def codes(self) -> set[str]:
        return {code for code, _ in self.why}

    def because(self, code: str, **values) -> "Line":
        return self if code in self.codes else replace(self, why=(*self.why, (code, TEXT[code][1].format(**values))))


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
    return abs(a - b) <= NEAR


def near_note(state: str) -> Note:
    text = "יש הודעה נוספת מהלקוח" + (", וההזמנה שלה כבר אושרה" if state == "approved" else "")
    return Note("confirm: another message", text, True)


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


def set_quantity(line: Line, read: ReadLine, product: Product | None, customer: Customer | None, exact: bool) -> Line:
    unit = read.unit
    if unit is None and not exact and CONTAINERS.match(read.words):
        unit = "other"
    line = replace(line, said_unit=unit)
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


def build(reading: Reading, adds: list[tuple[ReadLine, Match, Choice]], text: str, catalogue: Catalogue,
          customer: Customer | None, near: str | None = None, nicknames: dict[str, str] | None = None) -> Draft:
    """adds: every "add" line of the reading, in order. customer: None while the clerk has not chosen one (R-02).

    near: "open" or "approved", the state of another message of this customer within 2 hours (R-10).
    """
    if reading.kind == "not_order":
        return Draft(manual="not an order")
    if reading.usual and customer and not customer.basket:
        return Draft(manual="no usual basket")

    basket = dict(customer.basket) if reading.usual and customer else {}
    notes = [Note("customer note", remark, False) for remark in reading.remarks]
    if reading.needs_reply:
        notes.append(Note("confirm: rest of the message", reading.needs_reply, True))
    if near:
        notes.append(near_note(near))
    if reading.usual and customer is None:
        notes.append(Note("usual waits for customer", 'ביקשו "כרגיל". הסל יושלם אחרי בחירת לקוח', False))

    unclear: set[str] = set()
    for read in reading.lines:
        if read.action != "remove":
            continue
        found = find_in_basket(catalogue, read.words, read.hebrew, set(basket), nicknames)
        if found.sure and len(found.skus) == 1:
            del basket[found.skus[0]]
            notes.append(Note("removed", f"הורד מהסל: {catalogue.products[found.skus[0]].name}", False))
        elif found.skus:
            unclear.update(found.skus)
        else:
            notes.append(Note("confirm: not in basket", f"ביקשו להוריד מוצר שלא בסל: {read.words}", True))

    lines: list[Line] = []
    said = f" {normal(text)} "
    for read, match, choice in adds:
        line = pick_product(catalogue, read, choice, customer)
        product = catalogue.products[line.sku] if line.sku else None
        line = set_quantity(line, read, product, customer, exact=len(match.sure) == 1)
        if line.sku in basket:
            usual = basket.pop(line.sku)
            if line.quantity is not None and read.quantity is not None:
                line = replace(line, quantity=usual + line.quantity).because(
                    "usual plus", usual=number(usual), added=number(read.quantity))
        line = flag_unusual(line, customer)
        if "new to this customer" in line.codes and not line.candidates and not match.from_nickname:
            line = replace(line, candidates=match.candidates)  # perhaps a relative that they do buy
        if normal(read.words) not in said:
            line = line.because("not in the message")
        lines.append(line)
    skus = [line.sku for line in lines if line.sku]
    lines = [line.because("twice") if line.sku and skus.count(line.sku) > 1 else line for line in lines]

    for sku, quantity in basket.items():
        product = catalogue.products[sku]
        line = Line(product.name, sku, quantity, "basket").because("from history")
        if not product.active:
            line = replace(line, sku=None, candidates=suggestions(catalogue, product)).because("inactive")
        if sku in unclear:
            line = line.because("maybe removed")
        lines.append(line)

    if not lines and customer:
        return Draft(manual="nothing to order")
    return Draft(tuple(lines), tuple(notes))

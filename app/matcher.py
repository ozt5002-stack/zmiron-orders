"""Who is the customer, and which products may a line mean (R-02, R-03, R-04, R-17). Code only, no model.

The chooser and the clerk may only pick from what this file returns.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

MAX_CANDIDATES = 8
MIN_SCORE = 0.6     # below this a product is not offered
CLOSE_SCORE = 0.8   # a "remove" word this close to a basket product is worth asking about

FINAL_LETTERS = str.maketrans("ךםןףץ", "כמנפצ")
ENDINGS = re.compile(r"(ייה|יות|יה|ית|ות|ימ|ה|ת)$")  # plural and "of" forms: גבינה, גבינות, גבינת
SAME_SOUND = str.maketrans("טקעכ", "תכאכ")


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    category: str
    unit: str
    active: bool
    terms: tuple[str, ...]  # name and aliases, normalised


@dataclass(frozen=True)
class Match:
    """What one line may mean. `sure` needs no judgement; `candidates` are for the chooser."""
    sure: tuple[str, ...] = ()        # one SKU: exact. Several: the words are a shared name, so all are plausible
    candidates: tuple[str, ...] = ()  # sure ones, then the best others; at most 8, inactive products included
    from_nickname: bool = False


@dataclass(frozen=True)
class RemoveMatch:
    skus: tuple[str, ...] = ()
    sure: bool = True  # False: only a similar name was found, so a clerk must decide


@dataclass(frozen=True)
class Catalogue:
    products: dict[str, Product] = field(default_factory=dict)


def normal(text: str) -> str:
    """The same key for the same words: case, marks, spaces and final letters do not matter."""
    text = re.sub(r"[\u0591-\u05bd\u05bf-\u05c7\u064b-\u0652'\"`´׳״’‘“”]", "", text.lower())
    return " ".join(re.sub(r"[^\w%.]+|(?<!\d)\.|\.(?!\d)", " ", text).split()).translate(FINAL_LETTERS)


def nickname_key(words: str) -> str:
    """The key of a nickname, or "" when the words cannot be one: `normal` drops pictures, and 🍅 is not 🥒."""
    return "" if any(unicodedata.category(c) == "So" for c in words) else normal(words)


def skeleton(word: str) -> str:
    """How a word sounds without its vowels: עמבה and אמבא give the same."""
    return re.sub(r"[אהוי]", "", word.translate(SAME_SOUND))


def stem(word: str) -> str:
    short = ENDINGS.sub("", word)
    return short if len(short) >= 3 else word


def word_likeness(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if stem(a) == stem(b):
        return 0.95
    ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
    sound = skeleton(a)
    if len(sound) >= 2 and sound == skeleton(b):
        ratio = max(ratio, 0.85)
    if min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)):
        ratio = max(ratio, 0.8)
    return ratio


def likeness(words: str, term: str) -> float:
    """How well the customer's words fit a product name. Both normalised."""
    if words == term:
        return 1.0
    asked, named = words.split(), term.split()
    if not asked or not named:
        return 0.0
    best = [max(word_likeness(a, n) for n in named) for a in asked]
    covered = [max(word_likeness(a, n) for a in asked) for n in named]
    # The best word counts most: "פטריות טריות" must find "פטריות" even when the other word is new.
    return 0.5 * max(best) + 0.3 * sum(best) / len(best) + 0.2 * sum(covered) / len(covered)


def load_catalogue(con) -> Catalogue:
    aliases: dict[str, list[str]] = {}
    for row in con.execute("SELECT sku, alias FROM product_aliases"):
        aliases.setdefault(row["sku"], []).append(row["alias"])
    return Catalogue({row["sku"]: Product(
        row["sku"], row["name"], row["category"], row["unit"], bool(row["active"]),
        tuple(dict.fromkeys(normal(t) for t in (row["name"], *sorted(aliases.get(row["sku"], []))))))
        for row in con.execute("SELECT sku, name, category, unit, active FROM products ORDER BY sku")})


def customers_by_phone(con, phone: str) -> list[int]:
    """R-02: one customer means it is known; none or several means that the clerk chooses."""
    return [row[0] for row in con.execute(
        "SELECT customer_id FROM customer_phones WHERE phone = ? ORDER BY customer_id", (phone,))]


def load_nicknames(con, customer_id: int) -> dict[str, str]:
    """normalised words -> SKU, for this customer only. A nickname of an inactive product is ignored (R-17)."""
    return {normal(row["text"]): row["sku"] for row in con.execute(
        "SELECT n.text, n.sku FROM nicknames n JOIN products p ON p.sku = n.sku"
        " WHERE n.customer_id = ? AND p.active = 1 ORDER BY n.created_at", (customer_id,)) if normal(row["text"])}


def exact(catalogue: Catalogue, words: str) -> tuple[str, ...]:
    return tuple(p.sku for p in catalogue.products.values() if words and words in p.terms)


def score(product: Product, queries: list[str]) -> float:
    return max((likeness(q, t) for q in queries for t in product.terms), default=0.0)


def find_products(catalogue: Catalogue, words: str, standard: str | None = None,
                  nicknames: dict[str, str] | None = None, bought: set[str] = frozenset()) -> Match:
    """words: as the customer wrote them. standard: the reader's Hebrew name for them, used only to find candidates.

    bought: products of this customer in the last 90 days; they come first among equals.
    """
    said = normal(words)
    if nicknames and nickname_key(words) in nicknames:
        return Match(sure=(nicknames[said],), candidates=(nicknames[said],), from_nickname=True)
    sure = exact(catalogue, said)
    queries = [q for q in dict.fromkeys((said, normal(standard or ""))) if q]
    ranked = sorted(((score(p, queries), p.sku in bought, p.sku) for p in catalogue.products.values()),
                    key=lambda r: (-r[0], not r[1], r[2]))
    found = [sku for points, _, sku in ranked if points >= MIN_SCORE and sku not in sure]
    first = sorted(sure, key=lambda sku: (sku not in bought, sku))
    return Match(sure=tuple(first[:MAX_CANDIDATES]), candidates=tuple((first + found)[:MAX_CANDIDATES]))


def names_product(product: Product, query: str) -> bool:
    """All the asked words are in one of its names: "שמן" is in "שמן טיגון"."""
    asked = {stem(w) for w in query.split()}
    return any(asked <= {stem(w) for w in term.split()} for term in product.terms)


def find_in_basket(catalogue: Catalogue, words: str, standard: str | None, basket: set[str],
                   nicknames: dict[str, str] | None = None) -> RemoveMatch:
    """R-08: which basket products may "בלי X" mean? Sure only when nothing else in the basket could be meant."""
    products = Catalogue({sku: catalogue.products[sku] for sku in sorted(basket)})
    said = normal(words)
    own = [said, said[1:]] if said.startswith("ה") and len(said) > 3 else [said]  # "החומוס" is "חומוס"
    for query in own:
        if nicknames and nickname_key(words) and query in nicknames:
            return RemoveMatch((nicknames[query],) if nicknames[query] in basket else ())
    known = any(exact(catalogue, q) for q in own)
    # The reader's Hebrew never overrules words that the catalogue knows.
    queries = [q for q in dict.fromkeys(own if known else [*own, normal(standard or "")]) if q]
    hits = {sku for q in queries for sku in exact(products, q)}
    related = {p.sku for p in products.products.values() if any(names_product(p, q) for q in queries)}
    if hits or related:
        return RemoveMatch(tuple(sorted(hits | related)), sure=related <= hits)
    if known:
        return RemoveMatch()
    close = tuple(p.sku for p in products.products.values() if score(p, queries) >= CLOSE_SCORE)
    return RemoveMatch(close, sure=not close)

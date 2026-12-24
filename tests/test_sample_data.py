"""The sample data must really contain the cases that the spec and the rules talk about."""
import re
from collections import Counter, defaultdict

import pytest

from app.config import ROOT
from app.db import connect, init_db
from app.seed import load_samples, read
from scripts import make_data

DATA = ROOT / "data"
CATALOG = {p["sku"]: p for p in read(DATA / "catalog.csv")}
CUSTOMERS = {c["priority_code"]: c for c in read(DATA / "customers.csv")}
ORDERS = defaultdict(dict)  # (customer, time) -> {sku: quantity}
for row in read(DATA / "orders.csv"):
    ORDERS[row["priority_code"], row["ordered_at"]][row["sku"]] = float(row["quantity"])


def orders_of(code):
    return [lines for (c, _), lines in sorted(ORDERS.items()) if c == code]


def usual_basket(code):
    """R-07, written here on its own so that it checks the data and not the app."""
    last = orders_of(code)[-5:]
    count = Counter(sku for lines in last for sku in lines)
    return {sku: Counter(o[sku] for o in last if sku in o).most_common(1)[0][0] for sku, n in count.items() if n >= 3}


def matching(basket, word):
    return [sku for sku in basket if word in CATALOG[sku]["name"] or word in CATALOG[sku]["aliases"]]


def test_files_in_the_repo_are_what_the_script_writes(tmp_path):
    for folder in (tmp_path / "a", tmp_path / "b"):
        make_data.main(folder)
        for name in ("catalog.csv", "customers.csv", "orders.csv"):
            assert (folder / name).read_bytes() == (DATA / name).read_bytes()


def test_catalogue():
    assert len(CATALOG) >= 150
    assert len({p["name"] for p in CATALOG.values()}) == len(CATALOG)
    for p in CATALOG.values():
        assert p["sku"] and p["name"] and p["unit"] and int(p["price_agorot"]) > 0
        aliases = p["aliases"].split(";")
        assert all(aliases) and len(set(aliases)) == len(aliases)
    assert sum(p["active"] == "0" for p in CATALOG.values()) >= 3
    assert any(p["unit"] == 'ק"ג' for p in CATALOG.values())


def test_every_inactive_product_has_active_ones_in_its_category():
    active = {p["category"] for p in CATALOG.values() if p["active"] == "1"}
    assert {p["category"] for p in CATALOG.values() if p["active"] == "0"} <= active


def test_some_nicknames_belong_to_several_products():
    owners = Counter(a for p in CATALOG.values() if p["active"] == "1" for a in p["aliases"].split(";"))
    assert owners["שמן"] == 2
    assert owners["גבינה"] >= 3
    for word in ("טחינה", "חומוס"):  # the client's example must not be ambiguous
        assert owners[word] == 1


def test_prices_are_plausible():
    for p in CATALOG.values():
        low, high = (200, 3000) if p["unit"] == 'ק"ג' else (200, 60000)
        assert low <= int(p["price_agorot"]) <= high, p["name"]


def test_every_cheese_can_be_called_cheese():
    cheeses = [p for p in CATALOG.values() if p["active"] == "1" and p["name"].startswith("גבינ")]
    assert len(cheeses) >= 8 and all("גבינה" in p["aliases"].split(";") for p in cheeses)


@pytest.mark.parametrize("code, kinds", [("C1001", 0), ("C1006", 2), ("C1018", 1)])
def test_customers_for_the_ambiguous_cheese(code, kinds):
    bought = {sku for lines in orders_of(code) for sku in lines}
    assert sum("גבינה" in CATALOG[sku]["aliases"].split(";") for sku in bought) == kinds


def test_drinks_do_not_own_fruit_names():
    owned = {a for p in CATALOG.values() for a in p["aliases"].split(";")}
    assert not owned & {"תפוזים", "ענבים", "זית"}


def test_twenty_customers_have_three_months_of_orders():
    full = 0
    for code in CUSTOMERS:
        times = sorted(at for c, at in ORDERS if c == code)
        full += times[0] < "2026-10-01" and times[-1] >= "2026-12-20" and len(times) >= 12
    assert full == 20


def test_history_is_before_the_demo_date_and_never_on_saturday():
    for _, at in ORDERS:
        assert "2026-09-24" <= at[:10] <= "2026-12-23"
        assert make_data.date.fromisoformat(at[:10]).weekday() != 5


def test_history_quantities_follow_the_rules():
    for lines in ORDERS.values():
        for sku, quantity in lines.items():
            assert CATALOG[sku]["active"] == "1"
            assert quantity >= 1 and quantity == int(quantity)


@pytest.mark.parametrize("customer", make_data.customers(), ids=lambda c: c["priority_code"])
def test_usual_basket_is_the_planned_one(customer):
    names = {CATALOG[sku]["name"]: q for sku, q in usual_basket(customer["priority_code"]).items()}
    assert names == ({} if customer["new"] else dict(customer["usual"]))


def test_history_is_not_a_perfect_copy_every_time():
    assert len({tuple(sorted(lines.items())) for lines in orders_of("C1001")}) > 5


def test_customers_for_the_clients_example():
    assert matching(usual_basket("C1001"), "טחינה") == []
    tahini = matching(usual_basket("C1002"), "טחינה")
    assert [usual_basket("C1002")[sku] for sku in tahini] == [3]
    for code in ("C1001", "C1002"):
        assert len(matching(usual_basket(code), "חומוס")) == 1


def test_new_customer_has_too_few_orders():
    assert len(orders_of("C1021")) == 2


def test_only_one_phone_has_two_branches():
    phones = defaultdict(list)
    for c in CUSTOMERS.values():
        phones[c["phone"]].append(c)
    shared = [cs for cs in phones.values() if len(cs) > 1]
    assert len(shared) == 1 and [c["branch"] for c in shared[0]] == ["חיפה", "עכו"]


def test_no_phone_can_belong_to_a_person():
    assert all(re.fullmatch(r"\+972000000\d{3}", c["phone"]) for c in CUSTOMERS.values())


def test_loading_fills_an_empty_database_once(settings):
    init_db(settings.db_path)
    assert load_samples(settings.db_path) is True
    assert load_samples(settings.db_path) is False
    with connect(settings.db_path) as con:
        count = lambda table: con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        assert count("products") == len(CATALOG)
        assert count("customers") == count("customer_phones") == len(CUSTOMERS)
        assert count("past_orders") == len(ORDERS)
        assert count("past_order_lines") == sum(map(len, ORDERS.values()))
        row = con.execute("SELECT c.priority_code, sum(l.quantity) q FROM past_orders o JOIN customers c ON c.id = o.customer_id"
                          " JOIN past_order_lines l ON l.order_id = o.id WHERE c.priority_code = 'C1002' AND l.sku = '10001'").fetchone()
        assert row["q"] == sum(lines.get("10001", 0) for lines in orders_of("C1002"))


def test_an_empty_file_is_an_error_and_loads_nothing(settings, tmp_path):
    for name in ("catalog.csv", "customers.csv", "orders.csv"):
        (tmp_path / name).write_bytes((DATA / name).read_bytes())
    (tmp_path / "orders.csv").write_text("order,priority_code,ordered_at,sku,quantity\n", encoding="utf-8")
    init_db(settings.db_path)
    with pytest.raises(ValueError, match="orders.csv"):
        load_samples(settings.db_path, tmp_path)
    with connect(settings.db_path) as con:
        assert con.execute("SELECT count(*) FROM products").fetchone()[0] == 0


def test_a_loaded_database_does_not_need_the_files(client, settings, tmp_path):
    assert load_samples(settings.db_path, tmp_path / "missing") is False


def test_the_app_starts_with_the_sample_data(client, settings):
    with connect(settings.db_path) as con:
        assert con.execute("SELECT count(*) FROM products").fetchone()[0] == len(CATALOG)

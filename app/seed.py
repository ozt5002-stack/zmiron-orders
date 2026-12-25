"""Load the sample data into an empty database."""
import csv
import json
import shutil
from datetime import date, datetime
from pathlib import Path

from app.config import ROOT
from app.db import connect
from app.inbox import add_message

DEMO_DATE = date(2026, 12, 24)  # the sample orders end here
CLERKS = ["דנה", "מיכל", "רונית"]  # invented


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"{path} has no rows")
    return rows


def load_samples(db_path: Path, folder: Path = ROOT / "data") -> bool:
    """Returns False and changes nothing when the database already has products."""
    with connect(db_path, write=True) as con:
        if con.execute("SELECT 1 FROM products LIMIT 1").fetchone():
            return False
        catalog, customers, lines = (read(folder / f"{n}.csv") for n in ("catalog", "customers", "orders"))
        con.executemany(
            "INSERT INTO products (sku, name, category, unit, price, active)"
            " VALUES (:sku, :name, :category, :unit, :price_agorot, :active)", catalog)
        con.executemany(
            "INSERT INTO product_aliases (sku, alias) VALUES (?, ?)",
            [(p["sku"], alias) for p in catalog for alias in p["aliases"].split(";")])
        con.executemany("INSERT INTO clerks (name) VALUES (?)", [(c,) for c in CLERKS])
        ids = {}
        for c in customers:
            ids[c["priority_code"]] = con.execute(
                "INSERT INTO customers (priority_code, name, branch, agent) VALUES (?, ?, ?, ?)",
                (c["priority_code"], c["name"], c["branch"] or None, c["agent"])).lastrowid
            con.execute("INSERT INTO customer_phones (phone, customer_id) VALUES (?, ?)",
                        (c["phone"], ids[c["priority_code"]]))
        orders = {}
        for line in lines:
            if line["order"] not in orders:
                orders[line["order"]] = con.execute(
                    "INSERT INTO past_orders (customer_id, ordered_at) VALUES (?, ?)",
                    (ids[line["priority_code"]], line["ordered_at"])).lastrowid
        con.executemany(
            "INSERT INTO past_order_lines (order_id, sku, quantity) VALUES (?, ?, ?)",
            [(orders[line["order"]], line["sku"], float(line["quantity"])) for line in lines])
    return True


def load_messages(db_path: Path, uploads: Path, folder: Path = ROOT / "data") -> int:
    """Put the sample messages in the queue, as if they came from WhatsApp. A recording needs its audio file."""
    count = 0
    for row in json.loads((folder / "messages.json").read_text(encoding="utf-8")):
        at, name = datetime.fromisoformat(row["received_at"]), None
        if row["kind"] == "audio":
            source = folder / row["audio"]
            if not source.is_file():
                continue
            name = f"sample-{source.name}"
            uploads.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, uploads / name)
        add_message(db_path, f"sample-{row['id']}", row["phone"], at, text=None if name else row["text"], audio_path=name)
        count += 1
    return count


def hold_samples(db_path: Path) -> None:
    """Sample messages that still wait go to a clerk instead of to the model."""
    with connect(db_path, write=True) as con:
        con.execute("UPDATE messages SET status = 'manual', reason = 'failed'"
                    " WHERE external_id LIKE 'sample-%' AND status NOT IN ('manual', 'ready', 'approved')")

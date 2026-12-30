"""What a clerk may change in a draft, and the checks behind every change (R-02, R-05, R-09 to R-11, R-22).

Every change happens in one transaction: is the draft still open, is this the version she saw, change, log.
A line that she saved turns green, unless the rules still ask about it: then she confirms it once more (R-05, R-06).
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.basket import load_history
from app.db import connect, is_closed
from app.llm import utc_text
from app.matcher import Product, nickname_key
from app.near import TEXTS
from app.reader import ReadLine
from app.rules import (
    GREEN, RED, TEXT, TYPED_BEFORE, YELLOW, Customer, Line, flag_twice, flag_unusual, know_customer, quantity_ok, set_quantity, without_twin)

BY_CLERK = "clerk"
SAVED = "נשמר על ידי המוקדנית"
LOST = "quantity not in the message"
CLOSED = "ההודעה סגורה. כדי לשנות אותה מחזירים אותה לרשימה"


class Refused(Exception):
    """The change was not made. `status` is the HTTP code, the text is for the clerk."""

    def __init__(self, status: int, text: str):
        super().__init__(text)
        self.status = status


def audit(con, clerk: str, action: str, draft_id: int | None, before: dict | None, after: dict | None) -> None:
    """R-11. Ids, products and quantities only: never the customer's words."""
    con.execute("INSERT INTO audit_log (at, clerk, action, draft_id, before, after) VALUES (?, ?, ?, ?, ?, ?)",
                (utc_text(datetime.now(timezone.utc)), clerk, action, draft_id,
                 *(json.dumps(x, ensure_ascii=False) if x is not None else None for x in (before, after))))


def open_draft(con, draft_id: int, version: int) -> sqlite3.Row:
    """The draft, if it may still be changed by somebody who saw `version`."""
    row = con.execute("SELECT d.*, m.status AS message_status, m.received_at FROM drafts d JOIN messages m ON m.id = d.message_id"
                      " WHERE d.id = ?", (draft_id,)).fetchone()
    if row is None:
        raise Refused(404, "הטיוטה לא נמצאה")
    if row["status"] == "approved":
        raise Refused(409, "ההזמנה כבר אושרה")
    if is_closed(con, row["message_id"]):
        raise Refused(409, CLOSED)
    if row["status"] != "open" or row["message_status"] != "ready":
        raise Refused(409, "אי אפשר לשנות את הטיוטה הזו עכשיו")
    if row["version"] != version:
        raise Refused(409, "הטיוטה השתנתה בינתיים. היא נטענה מחדש, כדאי לבדוק שוב")
    return row


def changed(con, draft_id: int) -> None:
    con.execute("UPDATE drafts SET version = version + 1 WHERE id = ?", (draft_id,))


def find_product(con, sku: str) -> Product:
    row = con.execute("SELECT sku, name, category, unit, active FROM products WHERE sku = ?", (sku,)).fetchone()
    if row is None:
        raise Refused(422, "המוצר לא נמצא בקטלוג")
    if not row["active"]:
        raise Refused(422, "המוצר לא פעיל")
    return Product(row["sku"], row["name"], row["category"], row["unit"], bool(row["active"]), ())


def know(con, draft) -> Customer | None:
    at = datetime.fromisoformat(draft["received_at"])
    return know_customer(load_history(con, draft["customer_id"], at), at) if draft["customer_id"] else None


def check_quantity(quantity: float, product: Product) -> None:
    if not quantity_ok(quantity, product.unit):
        raise Refused(422, 'הכמות צריכה להיות 0.5 לפחות, בחצאים' if product.unit == 'ק"ג' else "הכמות צריכה להיות מספר שלם, 1 לפחות")


def finish(con, draft_id: int, line_id: int, line: Line, customer: Customer | None) -> Line:
    """The questions of R-05 and R-06 are asked again after every change, also about a product that she chose."""
    others = [Line(r["words"], r["sku"], r["quantity"], r["origin"]) for r in con.execute(
        "SELECT * FROM draft_lines WHERE draft_id = ? AND id != ?", (draft_id, line_id))]
    line = flag_unusual(line, customer)
    return flag_twice(line, [line, *others], customer)


def store(con, line_id: int, line: Line) -> dict:
    reason = " · ".join(text for _, text in line.why) or SAVED
    con.execute("UPDATE draft_lines SET sku = ?, quantity = ?, colour = ?, reason = ?, confirmed = 0 WHERE id = ?",
                (line.sku, line.quantity, line.colour, reason, line_id))
    return {"line": line_id, "sku": line.sku, "quantity": line.quantity, "colour": line.colour}


def settle_twins(con, draft_id: int, customer: Customer | None) -> None:
    """A line that was marked "appears twice" and is alone now is judged by what is left."""
    rows = con.execute("SELECT * FROM draft_lines WHERE draft_id = ?", (draft_id,)).fetchall()
    for row in rows:
        if row["confirmed"] or TEXT["twice"][1] not in (row["reason"] or "").split(" · ") or sum(r["sku"] == row["sku"] for r in rows) > 1:
            continue
        largest = customer.largest.get(row["sku"]) if customer else None
        con.execute("UPDATE draft_lines SET colour = ?, reason = ? WHERE id = ?",
                    (*without_twin(row["colour"], row["reason"], row["quantity"], largest), row["id"]))


def line_of(con, draft_id: int, line_id: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM draft_lines WHERE id = ? AND draft_id = ?", (line_id, draft_id)).fetchone()
    if row is None:
        raise Refused(404, "השורה לא נמצאה")
    return row


def change_line(db_path: Path, clerk: str, draft_id: int, version: int, line_id: int, sku: str | None, quantity: float | None) -> bool:
    """A product, a quantity or both. A product alone keeps the quantity the customer wrote, if its unit fits.

    Returns whether to ask "remember this nickname?": she chose another product for the customer's words (R-17).
    """
    with connect(db_path, write=True) as con:
        draft, row = open_draft(con, draft_id, version), line_of(con, draft_id, line_id)
        sku = sku or row["sku"]
        if sku is None:
            raise Refused(422, "קודם בוחרים מוצר")
        product, customer = find_product(con, sku), know(con, draft)
        line = Line(row["words"], sku, None, row["origin"], said_unit=row["said_unit"])
        if quantity is not None:
            check_quantity(quantity, product)
            line = Line(row["words"], sku, quantity, row["origin"], said_unit=row["said_unit"])
        else:
            said = ReadLine(action="add", words=row["words"], hebrew=row["words"], quantity=row["said_quantity"], unit=row["said_unit"])
            line = set_quantity(line, said, product, customer, [product])
        # R-22: only another quantity answers the mark. A product alone, or the same quantity, does not.
        if TEXT[LOST][1] in (row["reason"] or "").split(" · "):
            if quantity in (None, row["quantity"]):
                line = line.because(LOST)
            elif quantity != row["said_quantity"]:  # the model misread it, so it must not come back with another product
                con.execute("UPDATE draft_lines SET said_quantity = NULL WHERE id = ?", (line_id,))
        line = finish(con, draft_id, line_id, line, customer)
        before = {"line": line_id, "sku": row["sku"], "quantity": row["quantity"], "colour": row["colour"]}
        audit(con, clerk, "change line", draft_id, before, store(con, line_id, line))
        settle_twins(con, draft_id, customer)
        changed(con, draft_id)
        return sku != row["sku"] and row["origin"] == "message" and nickname_key(row["words"]) != "" and draft["customer_id"] is not None


def remember(db_path: Path, clerk: str, draft_id: int, version: int, line_id: int) -> None:
    """R-17: from now on these words mean this product, for this customer only. The draft itself does not change."""
    with connect(db_path, write=True) as con:
        draft, row = open_draft(con, draft_id, version), line_of(con, draft_id, line_id)
        if draft["customer_id"] is None or row["sku"] is None or row["origin"] != "message":
            raise Refused(422, "אפשר לזכור כינוי רק לשורה עם לקוח ועם מוצר")
        find_product(con, row["sku"])
        words = nickname_key(row["words"])
        if not words:
            raise Refused(422, "אי אפשר לזכור כינוי עם ציור או בלי אותיות")
        before = con.execute("SELECT sku FROM nicknames WHERE customer_id = ? AND text = ?", (draft["customer_id"], words)).fetchone()
        con.execute("INSERT INTO nicknames (customer_id, text, sku, clerk, created_at) VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT (customer_id, text) DO UPDATE SET sku = excluded.sku, clerk = excluded.clerk, created_at = excluded.created_at",
                    (draft["customer_id"], words, row["sku"], clerk, utc_text(datetime.now(timezone.utc))))
        audit(con, clerk, "remember nickname", draft_id, {"sku": before["sku"]} if before else None,
              {"line": line_id, "sku": row["sku"], "customer": draft["customer_id"]})


def add_line(db_path: Path, clerk: str, draft_id: int, version: int, sku: str, quantity: float) -> None:
    with connect(db_path, write=True) as con:
        draft, product = open_draft(con, draft_id, version), find_product(con, sku)
        check_quantity(quantity, product)
        line_id = con.execute("INSERT INTO draft_lines (draft_id, words, colour, origin) VALUES (?, ?, ?, ?)",
                              (draft_id, product.name, GREEN, BY_CLERK)).lastrowid
        line = finish(con, draft_id, line_id, Line(product.name, sku, quantity, BY_CLERK), know(con, draft))
        audit(con, clerk, "add line", draft_id, None, store(con, line_id, line))
        changed(con, draft_id)


def remove_line(db_path: Path, clerk: str, draft_id: int, version: int, line_id: int) -> None:
    with connect(db_path, write=True) as con:
        draft, row = open_draft(con, draft_id, version), line_of(con, draft_id, line_id)
        con.execute("DELETE FROM draft_lines WHERE id = ?", (line_id,))
        audit(con, clerk, "remove line", draft_id, {"line": line_id, "sku": row["sku"], "quantity": row["quantity"], "colour": row["colour"]}, None)
        settle_twins(con, draft_id, know(con, draft))
        changed(con, draft_id)


def confirm_line(db_path: Path, clerk: str, draft_id: int, version: int, line_id: int) -> None:
    with connect(db_path, write=True) as con:
        open_draft(con, draft_id, version)
        row = line_of(con, draft_id, line_id)
        if row["colour"] == RED:
            raise Refused(422, "שורה אדומה צריך להשלים, אי אפשר רק לאשר אותה")
        if row["colour"] != YELLOW:
            raise Refused(422, "בשורה הזו אין מה לאשר")
        con.execute("UPDATE draft_lines SET confirmed = 1 WHERE id = ?", (line_id,))
        audit(con, clerk, "confirm line", draft_id, None, {"line": line_id, "sku": row["sku"], "quantity": row["quantity"]})
        changed(con, draft_id)


def confirm_note(db_path: Path, clerk: str, draft_id: int, version: int, note_id: int) -> None:
    with connect(db_path, write=True) as con:
        open_draft(con, draft_id, version)
        if not con.execute("UPDATE draft_notes SET confirmed = 1 WHERE id = ? AND draft_id = ? AND must_confirm = 1",
                           (note_id, draft_id)).rowcount:
            raise Refused(404, "ההערה לא נמצאה")
        text = con.execute("SELECT text FROM draft_notes WHERE id = ?", (note_id,)).fetchone()["text"]
        # The kind and not the text: a note can hold the customer's own words, and the log is kept longer than those.
        about = "another message" if text in TEXTS.values() else "typed before" if text.startswith(TYPED_BEFORE) else "not in basket" if text.startswith("ביקשו להוריד") else "rest of the message"
        audit(con, clerk, "confirm note", draft_id, None, {"note": note_id, "about": about})
        changed(con, draft_id)


def choose_customer(db_path: Path, clerk: str, message_id: int, version: int | None, customer_id: int) -> None:
    """R-02. The message goes back to the queue, and the draft is computed again with this customer's history."""
    with connect(db_path, write=True) as con:
        message = con.execute("SELECT m.*, d.id AS draft_id, d.version, d.customer_id FROM messages m"
                              " LEFT JOIN drafts d ON d.message_id = m.id WHERE m.id = ?", (message_id,)).fetchone()
        if message is None:
            raise Refused(404, "ההודעה לא נמצאה")
        if message["status"] == "approved":
            raise Refused(409, "ההזמנה כבר אושרה")
        if is_closed(con, message_id):
            raise Refused(409, CLOSED)
        if message["status"] not in ("ready", "manual"):
            raise Refused(409, "ההודעה בעיבוד, עוד רגע אפשר לבחור לקוח")
        if message["version"] != version:
            raise Refused(409, "הטיוטה השתנתה בינתיים. היא נטענה מחדש, כדאי לבדוק שוב")
        if not message["reader_json"]:
            raise Refused(409, "ההודעה הזו לא עברה קריאה אוטומטית, מקלידים אותה ידנית")
        if con.execute("SELECT 1 FROM customers WHERE id = ?", (customer_id,)).fetchone() is None:
            raise Refused(422, "הלקוח לא נמצא")
        con.execute("UPDATE messages SET chosen_customer_id = ?, status = 'queued', reason = NULL WHERE id = ?", (customer_id, message_id))
        lost = [dict(r) for r in con.execute("SELECT sku, quantity FROM draft_lines WHERE draft_id = ? ORDER BY id", (message["draft_id"],))]
        audit(con, clerk, "choose customer", message["draft_id"],
              {"message": message_id, "customer": message["customer_id"], "lines": lost}, {"message": message_id, "customer": customer_id})

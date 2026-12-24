"""The customer's order history and usual basket (R-07). Code only, no model."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

HISTORY_DAYS = 90
LAST_ORDERS = 5
MIN_TIMES = 3


@dataclass(frozen=True)
class PastOrder:
    at: datetime
    lines: dict[str, float] = field(default_factory=dict)  # sku -> quantity
    id: int = 0  # decides between two orders of the same second


def load_history(con, customer_id: int, at: datetime) -> list[PastOrder]:
    """The customer's orders in the 90 days before the message, the 90th day included."""
    orders: dict[int, PastOrder] = {}
    for row in con.execute(
            "SELECT o.id, o.ordered_at, l.sku, l.quantity FROM past_orders o"
            " JOIN past_order_lines l ON l.order_id = o.id WHERE o.customer_id = ?", (customer_id,)):
        order = orders.setdefault(row["id"], PastOrder(datetime.fromisoformat(row["ordered_at"]), id=row["id"]))
        order.lines[row["sku"]] = row["quantity"]
    return in_window(list(orders.values()), at)


def in_window(orders: list[PastOrder], at: datetime) -> list[PastOrder]:
    at = at.astimezone(timezone.utc)  # in local time a clock change would move the limit by an hour
    return [o for o in orders if at - timedelta(days=HISTORY_DAYS) <= o.at < at]


def usual_basket(orders: list[PastOrder], at: datetime) -> dict[str, float]:
    """sku -> usual quantity. Empty when there is no usual basket: the message then goes to a clerk."""
    # Newest first: Counter keeps the first one it met on a tie, which is then the most recent quantity.
    last = sorted(in_window(orders, at), key=lambda o: (o.at, o.id), reverse=True)[:LAST_ORDERS]
    times = Counter(sku for order in last for sku in order.lines)
    return {sku: Counter(o.lines[sku] for o in last if sku in o.lines).most_common(1)[0][0]
            for sku, n in times.items() if n >= MIN_TIMES}

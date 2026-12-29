from datetime import date

import pytest

from app.db import connect
from app.report import day_counts
from tests.test_api import ORIGIN, filled, handle, send, signed_in  # noqa: F401 (fixture)


def act(client, message, action, **body):
    draft = client.get(f"/api/messages/{message}").json()["draft"]
    url = action.format(draft=draft["id"], line=draft["lines"][0]["id"])
    r = client.post(url, json={"version": draft["version"], **body}, headers=ORIGIN)
    assert r.status_code == 200, r.text


def ready(client, message):
    """Answer every question of the draft and approve it."""
    for kind in ("lines", "notes"):
        for item in client.get(f"/api/messages/{message}").json()["draft"][kind]:
            if not item["confirmed"] and (item.get("colour") == "yellow" or item.get("must_confirm")):
                act(client, message, f"/api/drafts/{{draft}}/{kind}/{item['id']}/confirm")
    act(client, message, "/api/drafts/{draft}/approve")


def test_the_counts_of_a_day_match_a_count_by_hand(signed_in, settings):  # noqa: F811
    new = [send(signed_in, f"5 עגבניות {n}", f"+9720000000{phone:02}").json()["id"] for n, phone in enumerate((1, 2, 8, 9, 10, 11, 99))]
    for n in range(6):
        handle(settings, ("עגבניות", 5), **({"kind": "not_order"} if n == 5 else {}))
    handle(settings, ("עגבניות", 5))  # an unknown phone

    ready(signed_in, new[0])                                                # as it was
    act(signed_in, new[1], "/api/drafts/{draft}/lines/{line}", quantity=6)  # another quantity
    ready(signed_in, new[1])
    act(signed_in, new[2], "/api/drafts/{draft}/lines", sku="60002", quantity=1)
    ready(signed_in, new[2])
    act(signed_in, new[3], "/api/drafts/{draft}/lines/{line}", quantity=6)  # corrected, not approved yet
    act(signed_in, new[6], f"/api/messages/{new[6]}/customer", customer_id=1)  # who it is, not a correction
    handle(settings)
    ready(signed_in, new[6])

    counts = signed_in.get("/api/day").json()
    assert counts == {"date": "2026-12-24", "received": 7, "approved_unchanged": 2, "approved_corrected": 2, "typed_with_draft": 0,
                      "typed_without_draft": 0, "handled": 0, "manual": 1, "waiting": 2}
    assert signed_in.get("/api/day?date=2026-12-23").json()["received"] == 0
    assert signed_in.get("/api/day?date=yesterday").status_code == 422


def test_another_customer_than_the_phone_says_is_a_correction(signed_in, settings):  # noqa: F811
    new = send(signed_in).json()["id"]
    handle(settings, ("עגבניות", 5))
    act(signed_in, new, f"/api/messages/{new}/customer", customer_id=2)
    handle(settings)
    ready(signed_in, new)
    assert signed_in.get("/api/day").json()["approved_corrected"] == 1


@pytest.mark.parametrize("at, day", [("2026-12-23T21:59:59Z", 23), ("2026-12-23T22:00:00Z", 24), ("2026-12-24T21:59:59Z", 24), ("2026-12-24T22:00:00Z", 25)])
def test_a_day_is_a_day_in_israel(signed_in, settings, at, day):  # noqa: F811
    with connect(settings.db_path) as con:
        con.execute("INSERT INTO messages (external_id, phone, kind, text, received_at) VALUES ('x', '+972000000001', 'text', 'x', ?)", (at,))
        assert [d for d in range(22, 27) if day_counts(con, date(2026, 12, d))["received"]] == [day]


def test_the_counts_need_a_login(client):
    assert client.get("/api/day").status_code == 401


def edit(client, new, **body):
    act(client, new, "/api/drafts/{draft}/lines/{line}", **body)


def choose(client, settings, new, customer):
    act(client, new, f"/api/messages/{new}/customer", customer_id=customer)
    handle(settings)


@pytest.mark.parametrize("phone, steps, corrected", [
    ("+972000000001", lambda c, s, new: edit(c, new, quantity=5), 0),  # opened and saved with the same values
    ("+972000000001", lambda c, s, new: choose(c, s, new, 1), 0),      # the customer that was there already
    ("+972000000001", lambda c, s, new: (choose(c, s, new, 2), choose(c, s, new, 1)), 0),  # and back
    ("+972000000099", lambda c, s, new: (choose(c, s, new, 2), choose(c, s, new, 1)), 0),  # unknown phone, second try
    ("+972000000099", lambda c, s, new: (edit(c, new, quantity=6), choose(c, s, new, 1)), 0),  # the edit is gone
    ("+972000000099", lambda c, s, new: (choose(c, s, new, 1), edit(c, new, quantity=6)), 1),
])
def test_only_a_real_change_is_a_correction(signed_in, settings, phone, steps, corrected):  # noqa: F811
    new = send(signed_in, phone=phone).json()["id"]
    handle(settings, ("עגבניות", 5))
    steps(signed_in, settings, new)
    ready(signed_in, new)
    counts = signed_in.get("/api/day").json()
    assert (counts["approved_corrected"], counts["approved_unchanged"]) == (corrected, 1 - corrected)

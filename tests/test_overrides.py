"""Hand overrides for when the bank feed is behind: a typed balance on a
linked account, and planned payments marked as already gone through."""
from backend.db import get_connection
from backend.overview import build_overview
from backend.sync import keeps_override
from tests.test_overview import ACCOUNTS, INCOME, ITEMS, PROFILES, TODAY, _monthday, _settings


def test_marked_payment_not_counted_again():
    items = ITEMS + [{"id": 9, "profile_id": 2, "bucket": "needs", "name": "Today bill", "amount": 50.0,
                      "account_id": 10, "schedule": _monthday(TODAY.day)}]
    settings = {p["id"]: _settings() for p in PROFILES}
    plain = build_overview(PROFILES, settings, INCOME, items, ACCOUNTS, TODAY, 3)
    ev = next(e for e in plain["events"] if e["name"] == "Today bill")
    assert not ev["done"] and ev["balance_after"] == 210.00 - 50
    marked = build_overview(PROFILES, settings, INCOME, items, ACCOUNTS, TODAY, 3, marked=[ev["key"]])
    ev = next(e for e in marked["events"] if e["name"] == "Today bill")
    assert ev["done"] and ev["done_by"] == "hand" and ev["balance_after"] == 210.00


def test_keeps_override_until_bank_figure_changes():
    acc = {"balance_source": "override", "bank_balance": 1500.50}
    assert keeps_override(acc, 1500.50)
    assert not keeps_override(acc, 1200.25)
    assert not keeps_override({"balance_source": "simplefin", "bank_balance": 1500.50}, 1500.50)


def _linked_account(client):
    pid = client.get("/api/profiles").get_json()[0]["id"]
    acc = client.post(f"/api/profiles/{pid}/accounts", json={"name": "Bills", "role": "bills", "balance": 0}).get_json()
    conn = get_connection()
    cid = conn.execute("INSERT INTO connections (provider, status) VALUES ('simplefin', 'active')").lastrowid
    conn.execute("UPDATE accounts SET connection_id = ?, external_id = 'x', balance = 1500.50, "
                 "balance_source = 'simplefin', bank_balance = 1500.50 WHERE id = ?", (cid, acc["id"]))
    conn.commit()
    conn.close()
    return acc["id"]


def test_typed_balance_on_linked_account(client):
    aid = _linked_account(client)
    row = client.put(f"/api/accounts/{aid}/balance", json={"balance": 1200.25}).get_json()
    assert row["balance"] == 1200.25 and row["balance_source"] == "override" and row["bank_balance"] == 1500.50
    # Typing again keeps the bank's figure, not the previous typed one.
    row = client.put(f"/api/accounts/{aid}/balance", json={"balance": 1180.00}).get_json()
    assert row["bank_balance"] == 1500.50
    row = client.delete(f"/api/accounts/{aid}/balance/override").get_json()
    assert row["balance"] == 1500.50 and row["balance_source"] == "simplefin"


def test_mark_done_route(client):
    assert client.post("/api/events/done", json={"key": "nonsense"}).status_code == 400
    key = "line_item:5::2026-12-15"
    assert client.post("/api/events/done", json={"key": key}).status_code == 204
    conn = get_connection()
    assert conn.execute("SELECT 1 FROM event_overrides WHERE key = ?", (key,)).fetchone()
    conn.close()
    assert client.delete("/api/events/done", json={"key": key}).status_code == 204
    conn = get_connection()
    assert not conn.execute("SELECT 1 FROM event_overrides WHERE key = ?", (key,)).fetchone()
    conn.close()


def test_forecast_skips_done_payments():
    from backend import forecast as fc
    from backend.reconcile import event_key
    from backend.overview import build_events
    items = ITEMS + [{"id": 9, "profile_id": 2, "bucket": "needs", "name": "Today bill", "amount": 50.0,
                      "account_id": 10, "schedule": _monthday(TODAY.day)}]
    settings = {p["id"]: _settings() for p in PROFILES}
    ev = next(e for e in build_events(PROFILES, INCOME, items, TODAY, TODAY.replace(day=TODAY.day) + __import__("datetime").timedelta(days=1))
              if e["name"] == "Today bill")
    plain = fc.run(PROFILES, settings, INCOME, items, ACCOUNTS, [], TODAY, 1)
    done = fc.run(PROFILES, settings, INCOME, items, ACCOUNTS, [], TODAY, 1, done={event_key(ev)})
    assert done["forecast"][0]["needs"] == plain["forecast"][0]["needs"] - 50
    assert done["forecast"][0]["balances"]["10"] == plain["forecast"][0]["balances"]["10"] + 50


def test_state_route_has_every_part(client):
    data = client.get("/api/state?days=7&months=2").get_json()
    assert {"overview", "forecast", "household", "now", "accounts", "transfers", "today"} <= set(data)
    assert len(data["overview"]["days"]) == 7
    assert len(data["forecast"]["forecast"]) == 3
    # The single routes read the same picture.
    assert client.get("/api/household").get_json()["income"] == data["household"]["income"]


def test_edit_box_balance_on_linked_account_is_typed(client):
    aid = _linked_account(client)
    row = client.put(f"/api/accounts/{aid}", json={"balance": 1190.75}).get_json()
    assert row["balance"] == 1190.75 and row["balance_source"] == "override" and row["bank_balance"] == 1500.50


def test_next_movement_skips_marked_payment():
    items = ITEMS + [{"id": 9, "profile_id": 2, "bucket": "needs", "name": "Today bill", "amount": 50.0,
                      "account_id": 10, "schedule": _monthday(TODAY.day)}]
    settings = {p["id"]: _settings() for p in PROFILES}
    plain = build_overview(PROFILES, settings, INCOME, items, ACCOUNTS, TODAY, 14)
    key = next(e["key"] for e in plain["events"] if e["name"] == "Today bill")
    ov = build_overview(PROFILES, settings, INCOME, items, ACCOUNTS, TODAY, 14, marked=[key])
    acc = next(a for p in ov["people"] for a in p["accounts"] if a["id"] == 10)
    assert acc["next"]["name"] != "Today bill"

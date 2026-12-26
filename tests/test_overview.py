from datetime import date, timedelta

from backend.overview import build_overview, occurrences


def _settings(**overrides):
    row = {
        "schedule_type": "monthday", "schedule_day": 28, "weekday": None, "week_ordinal": None,
        "interval_weeks": None, "anchor_date": None,
        "needs_pct": 0.5, "wants_pct": 0.3, "savings_pct": 0.2,
        "needs_label": "Bills", "wants_label": "Spending", "savings_label": "Savings",
    }
    row.update(overrides)
    return row


def _monthday(day):
    return {"type": "monthday", "day": day, "weekday": None, "week_ordinal": None,
            "interval_weeks": None, "anchor_date": None}


TODAY = date(2026, 11, 30)
PROFILES = [
    {"id": 1, "name": "Sam", "kind": "person"},
    {"id": 2, "name": "Alex", "kind": "person"},
    {"id": 3, "name": "Household", "kind": "household"},
]
ACCOUNTS = [
    {"id": 10, "profile_id": 2, "owner": "Alex", "name": "Bills", "role": "bills", "bank": "Starling",
     "balance": 210.00, "balance_updated": "2026-11-30", "sort_order": 0},
    {"id": 11, "profile_id": 2, "owner": "Alex", "name": "Income", "role": "income", "bank": "Barclays",
     "balance": 12.40, "balance_updated": "2026-11-01", "sort_order": 0},
]
INCOME = [
    {"id": 1, "profile_id": 2, "name": "Salary", "amount": 520.0, "account_id": 11, "schedule": _monthday(9)},
]
ITEMS = [
    {"id": 1, "profile_id": 2, "bucket": "needs", "name": "Gym", "amount": 25.00, "account_id": 10, "schedule": _monthday(3)},
    {"id": 2, "profile_id": 2, "bucket": "needs", "name": "Car insurance", "amount": 60.00, "account_id": 10, "schedule": _monthday(5)},
    {"id": 3, "profile_id": 2, "bucket": "needs", "name": "Phone and broadband", "amount": 160.00, "account_id": 10, "schedule": _monthday(7)},
    {"id": 4, "profile_id": 2, "bucket": "savings", "name": "Rainy day", "amount": 50.0, "account_id": None, "schedule": _monthday(1)},
    {"id": 5, "profile_id": 1, "bucket": "needs", "name": "Phone", "amount": 18.0, "account_id": None, "schedule": _monthday(1)},
]


def _overview(days=14, accounts=ACCOUNTS):
    settings = {p["id"]: _settings() for p in PROFILES}
    return build_overview(PROFILES, settings, INCOME, ITEMS, accounts, TODAY, days)


def test_occurrences_cover_range():
    start = date(2026, 11, 30)
    assert occurrences(_monthday(1), start, start + timedelta(days=40)) == [date(2026, 12, 1), date(2027, 1, 1)]
    assert occurrences({"type": "none"}, start, start + timedelta(days=40)) == []


def test_running_balance_flags_shortfall():
    ov = _overview()
    phone = next(e for e in ov["events"] if e["name"] == "Phone and broadband")
    assert phone["balance_after"] == -35.00
    assert phone["below_zero"] is True
    shortfall = ov["exceptions"][0]
    assert shortfall["level"] == "action"
    assert shortfall["type"] == "Shortfall"
    assert shortfall["person"] == "Alex"
    assert shortfall["figure"] == -35.00


def test_savings_items_never_scheduled():
    ov = _overview()
    assert all(e["name"] != "Rainy day" for e in ov["events"])


def test_stale_balance_and_unassigned_items_reported():
    ov = _overview()
    types = {(x["type"], x["person"]) for x in ov["exceptions"]}
    assert ("Stale balance", "Alex") in types
    assert ("No account", "Sam") in types


def test_person_status_and_budget():
    ov = _overview()
    people = {p["name"]: p for p in ov["people"]}
    assert people["Alex"]["status"] == "action"
    # Sam has an £18 bill and no income, so his plan is over-committed.
    assert people["Sam"]["status"] == "check"
    assert any(x["type"] == "Over-planned" and x["person"] == "Sam" for x in ov["exceptions"])
    assert people["Household"]["status"] == "ok"
    alex = people["Alex"]["budget"]
    assert alex["income"] == 520.0
    assert alex["buckets"]["needs"]["amount"] == 245.00
    assert alex["buckets"]["needs"]["label"] == "Bills"
    assert alex["free"] == round(520 - 245.00 - 50, 2)
    assert people["Alex"]["balance"] == 222.40


def test_next_movement_per_account():
    ov = _overview()
    bills = next(a for a in ov["people"][1]["accounts"] if a["id"] == 10)
    assert bills["next"] == {"date": "2026-12-03", "name": "Gym", "amount": -25.00}
    assert bills["shortfall"] == {"date": "2026-12-07", "balance": -35.00}


def test_household_target_weighted_by_income():
    ov = _overview()
    total = ov["totals"]["budget"]
    assert total["income"] == 520.0
    assert total["buckets"]["needs"]["target_pct"] == 0.5


def test_window_length():
    ov = _overview(days=7)
    assert len(ov["days"]) == 7
    assert ov["end"] == "2026-12-06"
    assert all(e["date"] <= "2026-12-06" for e in ov["events"])


def test_overview_route(client):
    resp = client.get("/api/overview?days=10")
    assert resp.status_code == 200
    body = resp.get_json()
    assert [p["name"] for p in body["people"]][-1] == "Household"
    assert len(body["days"]) == 10
    assert client.get("/api/overview?days=x").status_code == 400


def test_card_expiry_exceptions():
    from datetime import date
    from backend.overview import card_exceptions
    names = {1: "Sam"}
    acc = {"id": 1, "profile_id": 1, "owner": "Sam", "name": "Spending card", "card_last4": "4321", "card_expiry": "2027-01"}
    assert card_exceptions([acc], names, date(2026, 12, 31)) == []
    soon = card_exceptions([acc], names, date(2027, 1, 5))[0]
    assert soon["type"] == "Card expiring" and "ending 4321" in soon["detail"] and "Jan 2027" in soon["detail"]
    assert card_exceptions([acc], names, date(2027, 2, 1))[0]["type"] == "Card expired"
    assert card_exceptions([{**acc, "card_expiry": ""}], names, date(2027, 1, 5)) == []

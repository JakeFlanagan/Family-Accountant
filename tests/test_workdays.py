from datetime import date

from backend import workdays
from backend.overview import build_events, moved

MONTHLY_3RD = {"type": "monthday", "day": 3}


def test_bank_holidays_match_gov_uk():
    assert sorted(workdays.bank_holidays(2027)) == [
        date(2027, 1, 1), date(2027, 3, 26), date(2027, 3, 29), date(2027, 5, 3),
        date(2027, 5, 31), date(2027, 8, 30), date(2027, 12, 27), date(2027, 12, 28)]
    assert date(2028, 1, 3) in workdays.bank_holidays(2028)   # New Year on a Saturday
    assert date(2026, 12, 28) in workdays.bank_holidays(2026)  # Boxing Day on a Saturday


def test_pay_comes_early_and_bills_go_late():
    # 3 Jan 2027 is a Sunday and 1 Jan a bank holiday.
    assert workdays.paid_on(date(2027, 1, 3), early=True) == date(2026, 12, 31)
    assert workdays.paid_on(date(2027, 1, 3)) == date(2027, 1, 4)
    assert workdays.paid_on(date(2027, 1, 5)) == date(2027, 1, 5)


def test_moved_date_can_cross_the_window_edge():
    # Pay due 3 Jan lands on 31 Dec, inside a window that ends on 1 Jan.
    assert moved(MONTHLY_3RD, date(2026, 12, 20), date(2027, 1, 1), early=True) == [(date(2027, 1, 3), date(2026, 12, 31))]
    assert moved(MONTHLY_3RD, date(2026, 12, 20), date(2027, 1, 1)) == []


def test_events_use_the_day_money_moves():
    profiles = [{"id": 1, "name": "Sam", "kind": "person"}]
    income = [{"id": 1, "profile_id": 1, "name": "Pay", "amount": 100.0, "schedule": MONTHLY_3RD, "account_id": 1}]
    items = [{"id": 2, "profile_id": 1, "name": "Rent", "amount": 50.0, "bucket": "needs",
              "schedule": MONTHLY_3RD, "account_id": 1}]
    ev = {e["name"]: e["date"] for e in build_events(profiles, income, items, date(2026, 12, 20), date(2027, 1, 10))}
    assert ev == {"Pay": date(2026, 12, 31), "Rent": date(2027, 1, 4)}


def test_weekly_rows_follow_the_hub():
    from backend.forecast import weekly
    hub = {"id": 9, "balance": 100.0}
    to_role = {5: {"role": "spending"}, 6: {"role": "savings"}}
    ev = lambda d, kind, amount, **kw: {"date": d, "kind": kind, "amount": amount, "account_id": 9, "name": kind, **kw}
    events = [
        ev(date(2027, 1, 4), "income", 500.0),                       # Monday, week 1
        ev(date(2027, 1, 5), "needs", -50.0),
        ev(date(2027, 1, 6), "transfer", -40.0, leg="transfer_out", source={"id": 5}),
        ev(date(2027, 1, 11), "transfer", -300.0, leg="transfer_out", source={"id": 6}),
        ev(date(2027, 1, 12), "needs", -999.0, done=True),           # already in the balance
        {**ev(date(2027, 1, 6), "needs", -7.0), "account_id": 3},  # another account
    ]
    rows = weekly(events, hub, to_role, date(2027, 1, 6), date(2027, 1, 18))
    assert [r["start"] for r in rows] == ["2027-01-04", "2027-01-11"]
    w1, w2 = rows
    assert (w1["opening"], w1["income"], w1["bills"], w1["cards"], w1["closing"]) == (100.0, 500.0, 50.0, 40.0, 510.0)
    assert (w2["opening"], w2["savings"], w2["closing"], w2["low"]) == (510.0, 300.0, 210.0, 210.0)
    assert w1["week"] == 1


def test_transfer_made_by_hand_keeps_its_sunday():
    profiles = [{"id": 1, "name": "Sam", "kind": "person"}]
    sunday = {"type": "interval_weeks", "interval_weeks": 1, "anchor_date": "2027-01-03"}
    base = {"amount": 10.0, "from_account_id": 1, "to_account_id": 2, "from_profile_id": 1, "to_profile_id": 1,
            "from_name": "A", "to_name": "B", "schedule": sunday}
    transfers = [{**base, "id": 1, "by_hand": True}, {**base, "id": 2, "by_hand": False}]
    ev = build_events(profiles, [], [], date(2027, 1, 1), date(2027, 1, 8), transfers)
    dates = {(e["source"]["id"], e["date"]) for e in ev if e["leg"] == "transfer_out"}
    assert dates == {(1, date(2027, 1, 3)), (2, date(2027, 1, 4))}


def test_moved_payments_say_when_and_why():
    from backend.overview import holidays_between
    profiles = [{"id": 1, "name": "Sam", "kind": "person"}]
    items = [{"id": 2, "profile_id": 1, "name": "Karate", "amount": 75.0, "bucket": "needs", "account_id": 1,
              "schedule": {"type": "interval_weeks", "interval_weeks": 4, "anchor_date": "2026-12-28"}},
             {"id": 3, "profile_id": 1, "name": "Water", "amount": 50.0, "bucket": "needs", "account_id": 1,
              "schedule": {"type": "monthday", "day": 3}}]
    ev = {e["name"]: e for e in build_events(profiles, [], items, date(2026, 12, 20), date(2027, 1, 6))}
    assert (ev["Karate"]["date"], ev["Karate"]["due_date"], ev["Karate"]["moved_why"]) == (
        date(2026, 12, 29), "2026-12-28", "Boxing Day (substitute day)")
    assert (ev["Water"]["due_date"], ev["Water"]["moved_why"]) == ("2027-01-03", "weekend")
    assert holidays_between(date(2026, 12, 20), date(2027, 1, 6)) == {
        "2026-12-25": "Christmas Day", "2026-12-28": "Boxing Day (substitute day)", "2027-01-01": "New Year's Day"}

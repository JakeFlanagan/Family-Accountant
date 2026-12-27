"""Planned buys: pooling Wants for something and what's left each week."""

from datetime import date, timedelta

import pytest

from backend import overview as ov

SUNDAYS = [date(2030, 1, 6) + timedelta(weeks=n) for n in range(6)]


def _buy(parts, last=3, first=0, id=9, done=None):
    return {"id": id, "split": {"from": SUNDAYS[first].isoformat(), "to": SUNDAYS[last].isoformat(),
                                "parts": parts, "items": [], "done": done or {}}}


def _run(buys, each=50.0):
    transfers = [{"id": 10 + p, "amount_mode": "wants_weekly", "to_profile_id": p} for p in (1, 2)]
    amounts = {(t["id"], d): each for t in transfers for d in SUNDAYS}
    ov.apply_splits(amounts, transfers, buys)
    return [[amounts[(t["id"], d)] for d in SUNDAYS] for t in transfers]


def test_parts_add_up_to_the_penny_then_stop():
    a, b = _run([_buy({1: 50.01, 2: 20})])
    assert round(sum(50 - x for x in a), 2) == 50.01 and a[4:] == [50.0, 50.0]
    assert b == [45.0] * 4 + [50.0, 50.0]


def test_never_below_zero_and_the_rest_carries_on():
    a, b = _run([_buy({1: 120}, last=1)])
    assert a == [0.0, 0.0, 30.0, 50.0, 50.0, 50.0] and b == [50.0] * 6


def test_buys_stack():
    a, _ = _run([_buy({1: 40}), _buy({1: 20}, first=1, last=2, id=10)])
    assert a == [40.0, 30.0, 30.0, 40.0, 50.0, 50.0]


def test_what_was_already_put_in_stays_put():
    a, _ = _run([_buy({1: 60}, done={1: {SUNDAYS[0].isoformat(): 10.0, SUNDAYS[1].isoformat(): 10.0}})])
    assert a == [40.0, 40.0, 30.0, 30.0, 50.0, 50.0]


class _Day(date):
    now = date(2030, 1, 4)

    @classmethod
    def today(cls):
        return cls.now


@pytest.fixture()
def home(client, monkeypatch):
    from backend.routes import wants as route
    monkeypatch.setattr(_Day, "now", date(2030, 1, 4))
    monkeypatch.setattr(route, "date", _Day)
    profiles = client.get("/api/profiles").get_json()
    house = next(p for p in profiles if p["kind"] == "household")["id"]
    people = [p["id"] for p in profiles if p["kind"] == "person"][:2]
    while len(people) < 2:
        people.append(client.post("/api/profiles", json={"name": "Alex"}).get_json()["id"])
    bills = client.post(f"/api/profiles/{house}/accounts", json={"name": "Bills", "role": "bills", "balance": 2000}).get_json()["id"]
    client.post(f"/api/profiles/{house}/income", json={"name": "Pay", "amount": 2000, "account_id": bills,
                                                      "schedule": {"type": "monthday", "day": 3}})
    for p in people:
        card = client.post(f"/api/profiles/{p}/accounts", json={"name": "Card", "role": "spending", "balance": 0, "private": True}).get_json()["id"]
        assert client.post("/api/transfers", json={
            "amount_mode": "wants_weekly", "from_account_id": bills, "to_account_id": card, "by_hand": True,
            "schedule": {"type": "interval_weeks", "interval_weeks": 1, "anchor_date": "2029-12-02"}}).status_code == 201
    import os
    import sqlite3
    conn = sqlite3.connect(os.environ["DB_PATH"])
    conn.executemany("UPDATE profiles SET wants_share = 0.5 WHERE id = ?", [(p,) for p in people])
    conn.execute("UPDATE settings SET schedule_type = 'monthday', schedule_day = 3 WHERE profile_id = ?", (house,))
    conn.commit()
    conn.close()
    return {"house": house, "people": people, "bills": bills}


def _body(home, **kw):
    a, b = home["people"]
    return {"name": "Sofa", "items": [{"name": "Sofa", "amount": 70}, {"name": "Throw", "amount": 10}], "date": "2030-01-20",
            "month": "2030-01-03", "months": 1, "parts": {str(a): 40, str(b): 40}, "account_id": home["bills"], **kw}


def _left(view, pid):
    return {t["date"]: (t["usual"], t["left"]) for t in view["topups"] if t["profile_id"] == pid}


def test_month_takes_top_ups_mostly_inside_it(client, home):
    view = client.get("/api/wants").get_json()
    months = {t["date"]: t["month"] for t in view["topups"]}
    # Payday the 3rd: 27 Jan to 2 Feb is all January's; 3 Mar starts March's.
    assert months["2030-01-06"] == months["2030-01-27"] == "2030-01-03"
    assert months["2030-02-03"] == "2030-02-03" and months["2030-03-03"] == "2030-03-03"
    # 31 March has three days before payday and four after, so it's April's.
    assert months["2030-03-31"] == "2030-04-03"


def test_preview_then_save_then_delete(client, home):
    a = home["people"][0]
    before = client.get("/api/wants").get_json()
    p = client.post("/api/wants/preview", json=_body(home)).get_json()
    assert p["buy"]["amount"] == 80 and p["buy"]["from"] == "2030-01-06" and p["buy"]["to"] == "2030-01-27"
    assert [t["this"] for t in p["topups"] if t["profile_id"] == a] == [10.0] * 4
    assert client.get("/api/wants").get_json() == before
    r = client.post("/api/wants", json=_body(home))
    assert r.status_code == 201
    view = r.get_json()
    assert [t["left"] for t in p["topups"] if t["profile_id"] == a] == [_left(view, a)[d][1] for d in ("2030-01-06", "2030-01-13", "2030-01-20", "2030-01-27")]
    buy = view["buys"][0]
    assert buy["month"] == "2030-01-03" and buy["months"] == 1 and buy["people"][0]["to_go"] == 40
    # It's a one-off line on the household, so the calendar and forecast have it too.
    line = client.get(f"/api/profiles/{home['house']}/line_items").get_json()[0]
    assert line["planned_buy"] and line["amount"] == 80
    assert client.put(f"/api/profiles/{home['house']}/line_items/{line['id']}", json={**line, "amount": 5}).status_code == 409
    assert client.delete(f"/api/wants/{buy['id']}").get_json()["topups"] == before["topups"]


def test_price_change_part_way_keeps_what_was_sent(client, home, monkeypatch):
    a, b = home["people"]
    buy = client.post("/api/wants", json=_body(home)).get_json()["buys"][0]
    monkeypatch.setattr(_Day, "now", date(2030, 1, 15))
    view = client.put(f"/api/wants/{buy['id']}", json=_body(home, items=[{"name": "Sofa", "amount": 100}],
                                                             parts={str(a): 60, str(b): 40})).get_json()
    got = _left(view, a)
    assert [round(got[d][0] - got[d][1], 2) for d in ("2030-01-06", "2030-01-13", "2030-01-20", "2030-01-27")] == [10, 10, 20, 20]
    person = next(p for p in view["buys"][0]["people"] if p["id"] == a)
    assert person["paid"] == 20 and person["to_go"] == 40
    r = client.put(f"/api/wants/{buy['id']}", json=_body(home, parts={str(b): 80}))
    assert r.status_code == 400 and "already put in" in r.get_json()["error"]


def test_too_big_for_the_month_is_flagged(client, home):
    a, b = home["people"]
    p = client.post("/api/wants/preview", json=_body(home, items=[{"name": "Sofa", "amount": 1000}], parts={str(a): 500, str(b): 500})).get_json()
    assert p["buy"]["runs_over"] and p["buy"]["short"] == 0
    p = client.post("/api/wants/preview", json=_body(home, items=[{"name": "Sofa", "amount": 1000}], parts={str(a): 500, str(b): 500}, months=3)).get_json()
    assert not p["buy"]["runs_over"] and p["buy"]["months"] == 3


def test_bad_buys_are_refused(client, home):
    a, b = home["people"]
    for kw in ({"name": " "}, {"items": []}, {"items": [{"name": "x", "amount": 0}]}, {"items": ["x"]}, {"date": ""},
               {"parts": {}}, {"parts": {str(a): 40}}, {"parts": {str(home["house"]): 80}}, {"parts": {str(a): -10, str(b): 90}},
               {"months": 0}, {"month": "2029-01-03"}, {"month": None}, {"account_id": 999}):
        assert client.post("/api/wants", json=_body(home, **kw)).status_code == 400, kw
    assert client.put("/api/wants/999", json=_body(home)).status_code == 404
    assert client.delete("/api/wants/999").status_code == 404


def test_every_page_shows_the_same_top_up(client, home):
    """However far ahead a page looks, a top-up's size is the same."""
    import os
    import sqlite3

    from backend.state import build_state
    client.post("/api/wants", json=_body(home, months=3))
    conn = sqlite3.connect(os.environ["DB_PATH"])
    conn.row_factory = sqlite3.Row
    view = client.get("/api/wants").get_json()
    for days in (3, 14, 62):
        st = build_state(conn, _Day.now, days=days)
        seen = {-e["amount"] for e in st["overview"]["events"] if e.get("leg") == "transfer_out" and str(e["date"])[:10] == "2030-01-06"}
        nexts = {t["next_amount"] for t in st["transfers"]}
        want = {t["left"] for t in view["topups"] if t["date"] == "2030-01-06"}
        assert nexts == want
        assert seen == want
    conn.close()


def _db():
    import os
    import sqlite3
    conn = sqlite3.connect(os.environ["DB_PATH"])
    conn.row_factory = sqlite3.Row
    return conn


def test_bought_already_is_not_taken_off_twice(client, home):
    from backend.state import build_state
    conn = _db()

    def closing():
        st = build_state(conn, _Day.now)
        return next(w["closing"] for w in st["forecast"]["weeks"] if w["start"] == "2030-01-21")

    buy = client.post("/api/wants", json=_body(home)).get_json()["buys"][0]
    assert not buy["bought"]
    planned = closing()
    view = client.put(f"/api/wants/{buy['id']}", json=_body(home, bought=True)).get_json()
    assert view["buys"][0]["bought"] and closing() == planned + 80
    # Still being paid back each week, and changing the day doesn't lose the mark.
    assert view["buys"][0]["people"][0]["to_go"] == 40
    client.put(f"/api/wants/{buy['id']}", json=_body(home, bought=True, date="2030-01-22"))
    assert closing() == planned + 80
    assert not client.put(f"/api/wants/{buy['id']}", json=_body(home, bought=False)).get_json()["buys"][0]["bought"]
    assert closing() == planned
    client.put(f"/api/wants/{buy['id']}", json=_body(home, bought=True))
    client.delete(f"/api/wants/{buy['id']}")
    assert conn.execute("SELECT COUNT(*) FROM event_overrides").fetchone()[0] == 0
    conn.close()


def test_typed_balance_moves_every_figure_and_early_pay_waits(client, home):
    """A new balance moves everything worked out from it by the same amount.
    Pay due on payday (Sunday 3 Feb) lands Friday but isn't this month's."""
    from backend.state import build_state
    house, bills = home["house"], home["bills"]
    client.post(f"/api/profiles/{house}/line_items", json={"bucket": "needs", "name": "Water", "amount": 30, "account_id": bills,
                                                         "schedule": {"type": "monthday", "day": 28}})
    conn = _db()
    today = date(2030, 1, 28)

    def figures():
        st = build_state(conn, today)
        left = st["now"]["before_payday"]
        weeks = st["forecast"]["weeks"]
        flow = [e["balance_after"] for e in st["overview"]["events"] if e["account_id"] == bills]
        return left, [st["now"]["hub"]["balance"], left["balance"], left["lowest"], weeks[0]["closing"], weeks[5]["low"],
                      st["forecast"]["forecast"][6]["balances"][str(bills)], *flow]

    left, before = figures()
    assert left["balance"] == 1970 and left["in"] == 0 and left["out"] == 30
    assert [e["amount"] for e in left["early"]] == [2000] and left["early"][0]["date"] == "2030-02-01"
    assert client.put(f"/api/accounts/{bills}/balance", json={"balance": 1500}).status_code == 200
    _, after = figures()
    assert [round(b - a, 2) for a, b in zip(after, before)] == [500] * len(before)
    conn.close()

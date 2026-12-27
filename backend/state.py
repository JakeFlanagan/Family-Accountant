"""One picture of the household that every page reads.

Everything is loaded once and every figure is worked out from that same data:
balances (the bank's, or one typed in while the bank is behind), what has
already gone through (matched in the bank or marked by hand), the next days,
the shares and the months ahead. A change anywhere (a sync, a typed balance,
a payment marked done, an edited bill) changes this one picture, so every
page agrees.
"""

from datetime import date, timedelta

from backend import forecast as fc
from backend import household as hh
from backend import reconcile
from backend import schedule as sched_mod
from backend.overview import apply_running_balances, build_events, build_overview, moved, plan_context
from backend.routes.accounts import fetch_accounts
from backend.routes.profiles import list_profile_rows
from backend.routes.transfers import fetch_transfers, serialize as serialize_transfer

SCHED_COLS = "schedule_type, schedule_day, weekday, week_ordinal, interval_weeks, anchor_date"


def with_schedule(row):
    d = dict(row)
    d["schedule"] = sched_mod.schedule_from_row(row)
    return d


def load_matches(conn):
    import json
    manual = {r["key"]: json.loads(r["transaction_ids"])
              for r in conn.execute("SELECT key, transaction_ids FROM manual_matches").fetchall()}
    rules = {}
    for r in conn.execute("SELECT source_type, source_id, leg, account_id, pattern FROM match_rules").fetchall():
        rules.setdefault((r["source_type"], r["source_id"], r["leg"]), []).append(
            {"account_id": r["account_id"], "pattern": r["pattern"]})
    return manual, rules


def load_inputs(conn, today):
    profiles = [dict(r) for r in list_profile_rows(conn)]
    settings = {
        r["profile_id"]: r
        for r in conn.execute(
            f"SELECT profile_id, {SCHED_COLS}, needs_pct, wants_pct, savings_pct, "
            "needs_label, wants_label, savings_label FROM settings"
        ).fetchall()
    }
    income = [with_schedule(r) for r in conn.execute(
        f"SELECT id, profile_id, name, amount, account_id, {SCHED_COLS} FROM income_sources"
    ).fetchall()]
    items = [{**with_schedule(r), "split": hh.split_from_row(r)} for r in conn.execute(
        "SELECT id, profile_id, bucket, name, amount, account_id, essential, status, show_on_board, "
        f"{hh.SPLIT_COLS}, {SCHED_COLS} FROM line_items"
    ).fetchall()]
    accounts = fetch_accounts(conn)
    transfers = [serialize_transfer(r, today) for r in fetch_transfers(conn)]
    # A line paid by a standing order takes its figure from the order.
    items = hh.cover_lines(items, transfers)

    since = today - timedelta(days=reconcile.LOOKBACK_DAYS + reconcile.DATE_SLACK_DAYS)
    recent = [dict(r) for r in conn.execute(
        "SELECT id, account_id, date, amount, description FROM transactions WHERE date >= ?", (since.isoformat(),)
    ).fetchall()]
    manual, rules = load_matches(conn)
    # Hand-matched transactions can be older than the usual window.
    have = {t["id"] for t in recent}
    wanted = sorted({i for ids in manual.values() for i in ids} - have)
    if wanted:
        recent += [dict(r) for r in conn.execute(
            "SELECT id, account_id, date, amount, description FROM transactions WHERE id IN (%s)"
            % ",".join("?" * len(wanted)), wanted,
        ).fetchall()]
    connections = [dict(r) for r in conn.execute(
        "SELECT c.id, c.provider, c.label, c.status, c.valid_until, c.last_error, c.last_sync, "
        "(SELECT a.profile_id FROM accounts a WHERE a.connection_id = c.id ORDER BY a.id LIMIT 1) AS profile_id "
        "FROM connections c"
    ).fetchall()]
    return {
        "profiles": profiles, "settings": settings, "income": income, "items": items,
        "accounts": accounts, "transfers": transfers, "transactions": recent,
        "connections": connections,
        "dismissed": [r["key"] for r in conn.execute("SELECT key FROM dismissals").fetchall()],
        "marked": [r["key"] for r in conn.execute("SELECT key FROM event_overrides").fetchall()],
        "manual": manual, "rules": rules,
    }


def household_view(inp, today=None):
    """The one household budget plus every income and bill line with its
    monthly figure and next date. The Budget page, the Schedule page and the
    editors all read these lines, so a line looks the same everywhere."""
    from backend.overview import next_moving
    from backend.routes.line_items import serialize_item

    today = today or date.today()
    budget = hh.household_budget(inp["profiles"], inp["settings"], inp["income"], inp["items"])
    names = {p["id"]: p["name"] for p in inp["profiles"]}

    def income_row(r):
        nxt = next_moving(r["schedule"], today, early=True)
        return {"id": r["id"], "profile_id": r["profile_id"], "name": r["name"], "amount": r["amount"],
                "account_id": r["account_id"], "schedule": r["schedule"],
                "next_date": nxt.isoformat() if nxt else None}

    def finish(row, src):
        row["person"] = names.get(src["profile_id"], "")
        row["monthly"] = round(hh.per_month(src["amount"], src["schedule"]), 2)
        return row

    return {
        **budget,
        "income_lines": [finish(income_row(r), r) for r in inp["income"]],
        "lines": [finish(serialize_item(r, today), r) for r in inp["items"]],
        "labels": {b: v["label"] for b, v in budget["buckets"].items()},
    }


def hub_account(accounts, profiles):
    """Household Bills: the household's bills account everything runs through."""
    house = hh.household_profile(profiles)
    if not house:
        return None
    mine = [a for a in accounts if a["profile_id"] == house["id"] and not a.get("private")]
    return next((a for a in mine if a["role"] == "bills"), mine[0] if mine else None)


def now_view(inp, overview, done, today):
    """The figures for the Now page: the hub balance, what's left before the
    household's next payday, and this week's money onto each card."""
    accounts, profiles = inp["accounts"], inp["profiles"]
    hub = hub_account(accounts, profiles)
    house = hh.household_profile(profiles)
    by_id = {a["id"]: a for a in accounts}
    out = {"hub": None, "payday": None, "before_payday": None, "cards": [], "as_of": None}

    syncs = [c["last_sync"] for c in inp["connections"] if c.get("last_sync")]
    out["as_of"] = max(syncs) if syncs else None

    if house and house["id"] in inp["settings"]:
        reset = sched_mod.schedule_from_row(inp["settings"][house["id"]])
        payday = sched_mod.next_occurrence(reset, today, inclusive=False)
        out["payday"] = payday.isoformat() if payday else None
    else:
        payday = None

    if hub:
        out["hub"] = {k: hub.get(k) for k in ("id", "name", "owner", "balance", "balance_source", "bank_balance",
                                              "override_at", "balance_updated", "data_through")}
        if payday:
            # Everything due on the hub up to the day before payday.
            p = inp
            _, _, amounts, funded = plan_context(p["profiles"], p["settings"], p["income"], p["items"],
                                                 p["transfers"], today, payday)
            events = build_events(p["profiles"], p["income"], p["items"], today, payday, p["transfers"],
                                  amounts, funded)
            # Pay due on payday that a weekend or bank holiday brings in early is
            # the next month's money, so it isn't part of what's left of this one.
            early = [e for e in events if e["kind"] == "income" and e.get("due_date", "") >= payday.isoformat()]
            events = [e for e in events if e not in early]
            for e in events:
                e["done"] = reconcile.event_key(e) in done
            tracked = [a for a in accounts if not a.get("private")]
            apply_running_balances(events, tracked)
            mine = [e for e in events if e.get("account_id") == hub["id"]]
            end = mine[-1]["balance_after"] if mine else hub["balance"]
            low = min([hub["balance"]] + [e["balance_after"] for e in mine if e.get("balance_after") is not None])
            low_ev = next((e for e in mine if e.get("balance_after") == low), None)
            out["before_payday"] = {
                "balance": end,
                "lowest": low,
                "lowest_date": low_ev["date"].isoformat() if low_ev else today.isoformat(),
                "out": round(-sum(e["amount"] for e in mine if e["amount"] < 0 and not e.get("done")), 2),
                "in": round(sum(e["amount"] for e in mine if e["amount"] > 0 and not e.get("done")), 2),
                "early": [{"name": e["name"], "amount": e["amount"], "date": e["date"].isoformat()}
                          for e in early if e.get("account_id") == hub["id"]],
            }

    # Money onto each card in the next 7 days (food, fuel, spending).
    week_end = (today + timedelta(days=7)).isoformat()
    cards = {}
    for e in overview["events"]:
        if e["kind"] != "transfer" or e.get("leg") != "transfer_out" or e["date"] > week_end:
            continue
        t = next((t for t in inp["transfers"] if t["id"] == e["source"]["id"]), None)
        dest = by_id.get(t["to_account_id"]) if t else None
        if not dest or not (dest.get("private") or dest["role"] == "spending"):
            continue
        c = cards.setdefault(dest["id"], {"account_id": dest["id"], "name": e["name"].lstrip("→ ").strip(),
                                          "private": bool(dest.get("private")), "balance": dest["balance"],
                                          "amount": 0.0, "date": e["date"]})
        c["amount"] = round(c["amount"] - e["amount"], 2)
    out["cards"] = list(cards.values())
    return out


def next_amounts(inp, today):
    """Each transfer's next amount, worked out once here so every page shows
    the same figure (a spending top-up's size changes week to week)."""
    nexts = {}
    for t in inp["transfers"]:
        # The due date behind the next day money moves (a weekend one waits).
        due = None
        if t["next_date"]:
            nd = date.fromisoformat(t["next_date"])
            due = next((dd for dd, d in moved(t["schedule"], nd, nd + timedelta(days=1),
                                               shift=not t.get("by_hand")) if d == nd), None)
        nexts[t["id"]] = due
    ends = [d for d in nexts.values() if d]
    amounts = {}
    if ends:
        _, _, amounts, _ = plan_context(inp["profiles"], inp["settings"], inp["income"], inp["items"],
                                        inp["transfers"], today, max(ends) + timedelta(days=1))
    for t in inp["transfers"]:
        due = nexts[t["id"]]
        t["next_amount"] = amounts.get((t["id"], due), t["amount"]) if due else None


def build_state(conn, today=None, days=14, months=12, parts=("overview", "forecast", "household", "now")):
    today = today or date.today()
    inp = load_inputs(conn, today)
    p = inp
    overview = build_overview(
        p["profiles"], p["settings"], p["income"], p["items"], p["accounts"], today, days, p["transfers"],
        transactions=p["transactions"], connections=p["connections"], dismissed=p["dismissed"],
        manual=p["manual"], rules=p["rules"], marked=p["marked"],
    )
    # Already in today's balances: seen in the bank today, or marked by hand
    # (marks can be for any date, e.g. income that came early).
    done = {e["key"] for e in overview["events"] if e.get("done")} | set(p["marked"])

    next_amounts(p, today)
    out = {"today": today.isoformat(), "accounts": p["accounts"], "transfers": p["transfers"]}
    if "overview" in parts:
        out["overview"] = overview
    if "forecast" in parts:
        history = [dict(r) for r in conn.execute("SELECT account_id, date, amount FROM transactions").fetchall()]
        out["forecast"] = fc.run(p["profiles"], p["settings"], p["income"], p["items"], p["accounts"],
                                 p["transfers"], today, months, history, done,
                                 hub_id=(hub_account(p["accounts"], p["profiles"]) or {}).get("id"))
    if "household" in parts:
        out["household"] = household_view(p, today)
    if "now" in parts:
        out["now"] = now_view(p, overview, done, today)
    return out

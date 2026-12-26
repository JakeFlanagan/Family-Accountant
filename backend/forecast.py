"""The plan run forward month by month, joined to what actually happened.

Forward: every income, bill and transfer on its schedule, with worked-out
top-ups recalculated as they would be, from today's balances. Spending cards
and private accounts are treated as spent: what goes onto them is gone, so
they aren't projected.

Backward: each account's balance at the end of past months, rebuilt from its
current balance and the transactions held since.
"""

from datetime import date, timedelta

from backend import reconcile
from backend.overview import apply_running_balances, build_events, holidays_between, plan_context

MAX_MONTHS = 60
MAX_WEEKS = 26


def _month(d):
    return d.isoformat()[:7]


def _add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _r(x):
    return round(x + 0.0, 2)


def projected_accounts(accounts):
    """Accounts whose balance can be projected: not private, not a spending card."""
    return [a for a in accounts if not a.get("private") and a.get("role") != "spending"]


def weekly(events, hub, to_role, today, end):
    """The hub account week by week (Monday to Sunday) from this week: what
    comes in, what goes out and where, and its balance at the end of each week
    and at its lowest."""
    first = today - timedelta(days=today.weekday())
    count = min(MAX_WEEKS, max(1, (end - first).days // 7))
    rows = []
    for i in range(count):
        start = first + timedelta(weeks=i)
        rows.append({"start": start.isoformat(), "week": start.isocalendar()[1],
                     "holidays": holidays_between(start, start + timedelta(days=7)),
                     "income": 0.0, "bills": 0.0, "cards": 0.0, "savings": 0.0, "moves": 0.0})
    balance = hub["balance"]
    by_week = {r["start"]: r for r in rows}
    for r in rows:
        r["opening"] = balance
        r["low"], r["low_date"], r["low_name"] = balance, None, None
        wk_end = (date.fromisoformat(r["start"]) + timedelta(days=7)).isoformat()
        for e in events:
            if e.get("account_id") != hub["id"] or e.get("done"):
                continue
            d = e["date"].isoformat()
            if not (r["start"] <= d < wk_end):
                continue
            if e["kind"] == "income":
                r["income"] += e["amount"]
            elif e["kind"] in ("needs", "wants"):
                r["bills"] += -e["amount"]
            elif e.get("leg") == "transfer_out":
                dest = to_role.get(e["source"]["id"], {})
                if dest.get("private") or dest.get("role") == "spending":
                    r["cards"] += -e["amount"]
                elif dest.get("role") == "savings":
                    r["savings"] += -e["amount"]
                else:
                    r["moves"] += e["amount"]
            else:
                r["moves"] += e["amount"]
            balance += e["amount"]
            if balance < r["low"]:
                r["low"], r["low_date"], r["low_name"] = balance, d, e["name"]
        r["closing"] = balance
        for k in ("opening", "income", "bills", "cards", "savings", "moves", "closing", "low"):
            r[k] = _r(r[k])
    return rows


def run(profiles, settings, income, items, accounts, transfers, today, months, transactions=(), done=(), hub_id=None):
    months = max(1, min(int(months), MAX_MONTHS))
    end = _add_months(today.replace(day=1), months + 1)
    tracked = projected_accounts(accounts)
    tracked_ids = {a["id"] for a in tracked}
    by_id = {a["id"]: a for a in accounts}

    _, household, amounts, funded = plan_context(profiles, settings, income, items, transfers, today, end)
    events = build_events(profiles, income, items, today, end, transfers, amounts, funded)
    # Anything already in today's balances (seen in the bank, or marked by
    # hand) isn't counted again.
    done = set(done)
    for e in events:
        e["done"] = reconcile.event_key(e) in done
    apply_running_balances(events, tracked)

    # Where each transfer goes, to sort its outflow into a kind.
    to_role = {t["id"]: by_id.get(t["to_account_id"], {}) for t in transfers}

    keys = [_month(_add_months(today.replace(day=1), i)) for i in range(months + 1)]
    flows = {k: {"income": 0.0, "needs": 0.0, "wants": 0.0, "topups": 0.0, "savings": 0.0} for k in keys}
    # Weekly top-ups go four or five times a month, so a five-week month
    # leaves less over. Count each top-up's goes in the month to say so.
    topup_goes = {k: {} for k in keys}
    lows = {k: {} for k in keys}
    balance = {a["id"]: a["balance"] for a in tracked}
    month_end = {}
    current = keys[0]
    for e in events:
        k = _month(e["date"])
        if k not in flows:
            continue
        while current != k:
            month_end[current] = dict(balance)
            current = keys[keys.index(current) + 1]
        # The month's money counts by the month it's due: Pay due on the 3rd
        # belongs to that month even when a weekend brings it in early.
        bk = e.get("due_date", e["date"].isoformat())[:7]
        if e.get("done") or bk not in flows:
            pass
        elif e["kind"] == "income":
            flows[bk]["income"] += e["amount"]
        elif e["kind"] in ("needs", "wants"):
            flows[bk][e["kind"]] += -e["amount"]
        elif e.get("leg") == "transfer_out":
            dest = to_role.get(e["source"]["id"], {})
            if dest.get("private") or dest.get("role") == "spending":
                flows[bk]["topups"] += -e["amount"]
                tid = e["source"]["id"]
                topup_goes[bk][tid] = topup_goes[bk].get(tid, 0) + 1
            elif dest.get("role") == "savings":
                flows[bk]["savings"] += -e["amount"]
        acc = e.get("account_id")
        if acc in tracked_ids and e.get("balance_after") is not None:
            balance[acc] = e["balance_after"]
            low = lows[k].get(acc)
            if low is None or e["balance_after"] < low["balance"]:
                lows[k][acc] = {"balance": e["balance_after"], "date": e["date"].isoformat(), "name": e["name"]}
    while current != keys[-1]:
        month_end[current] = dict(balance)
        current = keys[keys.index(current) + 1]
    month_end[keys[-1]] = dict(balance)

    forecast = []
    for k in keys:
        f = {key: _r(v) for key, v in flows[k].items()}
        f["net"] = _r(f["income"] - f["needs"] - f["wants"] - f["topups"] - f["savings"])
        # Most goes of any one top-up in the month: 5 for a five-Monday month.
        f["topup_weeks"] = max(topup_goes[k].values(), default=0)
        forecast.append({
            "month": k, "balances": {str(i): _r(v) for i, v in month_end[k].items()},
            "lows": {str(i): v for i, v in lows[k].items()}, **f,
        })

    # Past month-ends from transactions: balance then = balance now less
    # everything that landed after that month ended.
    history = []
    by_acc = {}
    for t in transactions:
        if t["account_id"] in tracked_ids:
            by_acc.setdefault(t["account_id"], []).append(t)
    if by_acc:
        first = min(min(t["date"] for t in ts) for ts in by_acc.values())
        m = date.fromisoformat(first[:7] + "-01")
        while _month(m) < _month(today):
            month_end_day = (_add_months(m, 1) - timedelta(days=1)).isoformat()
            balances = {}
            for acc_id, ts in by_acc.items():
                if min(t["date"] for t in ts)[:7] > _month(m):
                    continue
                later = sum(t["amount"] for t in ts if t["date"] > month_end_day)
                balances[str(acc_id)] = _r(by_id[acc_id]["balance"] - later)
            history.append({"month": _month(m), "balances": balances})
            m = _add_months(m, 1)

    hub = by_id.get(hub_id)
    weeks = weekly(events, hub, to_role, today, end) if hub and hub_id in tracked_ids else []

    return {
        "today": today.isoformat(),
        "hub": {"id": hub["id"], "name": hub["name"]} if weeks else None,
        "weeks": weeks,
        "accounts": [{"id": a["id"], "name": a["name"], "owner": a.get("owner", ""), "role": a["role"],
                      "balance": a["balance"]} for a in tracked],
        "history": history,
        "forecast": forecast,
        "household": household,
    }

"""Planned buys: things people pool their Wants for.

A buy sits on the calendar on the day it's bought and is paid for out of a
month's Wants. A month here is a pay cycle. Each person's part comes off
their weekly top-ups in that month, so this works out what's left each week.
"""

from datetime import date, timedelta

from backend import household as hh
from backend import schedule as sched_mod
from backend import reconcile
from backend.overview import _cycle, build_events, plan_context

MONTHS_AHEAD = 12


def reset_schedule(inp):
    """When a month's Wants start: the household's payday, or the 1st."""
    house = hh.household_profile(inp["profiles"])
    row = inp["settings"].get(house["id"]) if house else None
    reset = sched_mod.schedule_from_row(row) if row else {"type": "none"}
    if reset["type"] == "none":
        reset = sched_mod.normalize_schedule({"type": "monthday", "day": 1})
    return reset


def spenders(inp):
    """People sent weekly spending money that works out its own amount."""
    paid = {t["to_profile_id"] for t in inp["transfers"] if t["amount_mode"] == "wants_weekly"}
    return [p for p in inp["profiles"] if p["id"] in paid]


def project(inp, today):
    """Every top-up from recent weeks to a year ahead, with what planned buys
    take from it, and the months they belong to.

    A top-up belongs to the month most of its days fall in, so one sent three
    days before payday counts towards the next month.
    """
    reset = reset_schedule(inp)
    end = today + timedelta(days=31 * (MONTHS_AHEAD + 1))
    log = []
    _, _, amounts, _ = plan_context(inp["profiles"], inp["settings"], inp["income"], inp["items"],
                                    inp["transfers"], today - timedelta(days=62), end, log)
    taken = {}
    for item_id, pid, tid, day, amount in log:
        taken.setdefault((tid, day), {})[item_id] = amount
    by_id = {t["id"]: t for t in inp["transfers"] if t["amount_mode"] == "wants_weekly"}
    topups, months = [], {}
    for (tid, day), left in sorted(amounts.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if tid not in by_id or day >= end:
            continue
        after = sched_mod.next_occurrence(by_id[tid]["schedule"], day, inclusive=False)
        span = (after - day).days if after else 7
        first, nxt = _cycle(reset, day + timedelta(days=span // 2))
        key = first.isoformat()
        months.setdefault(key, {"key": key, "start": key, "end": (nxt - timedelta(days=1)).isoformat()})
        buys = taken.get((tid, day), {})
        topups.append({"date": day.isoformat(), "month": key, "profile_id": by_id[tid]["to_profile_id"],
                       "usual": round(left + sum(buys.values()), 2), "left": left, "buys": buys,
                       "sent": day < today})
    ordered = [months[k] for k in sorted(months)]
    # The last month is cut short by the end of the window.
    return topups, ordered[:-1]


def open_months(topups, months, since):
    """Months that still have a top-up on or after since."""
    live = {t["month"] for t in topups if t["date"] >= since}
    return [m for m in months if m["key"] in live]


def window(topups, months, key, count, since):
    """First and last top-up of count months starting with key, or None."""
    keys = [m["key"] for m in months]
    if key not in keys:
        return None
    chosen = set(keys[keys.index(key):keys.index(key) + count])
    days = [t["date"] for t in topups if t["month"] in chosen and t["date"] >= since]
    return (min(days), max(days)) if days else None


def event_key(item):
    """The key its payment has on the timeline, on the working day it goes out."""
    day = date.fromisoformat(item["schedule"]["anchor_date"])
    events = build_events([], [], [item], day, day + timedelta(days=15))
    return reconcile.event_key(events[0])


def describe(item, topups, today, marked=()):
    """A buy as the Wants page shows it."""
    split = item["split"]
    mine = [t for t in topups if item["id"] in t["buys"]]
    paying = sorted({t["month"] for t in topups if split["from"] <= t["date"] <= split["to"]})
    people = []
    for pid, part in split["parts"].items():
        rows = [t for t in mine if t["profile_id"] == pid]
        paid = round(sum(t["buys"][item["id"]] for t in rows if t["sent"]), 2)
        people.append({"id": pid, "part": part, "paid": paid, "to_go": round(part - paid, 2)})
    covered = round(sum(t["buys"][item["id"]] for t in mine), 2)
    last = max((t["date"] for t in mine), default=split["to"])
    return {
        "id": item["id"], "name": item["name"], "amount": item["amount"], "account_id": item["account_id"],
        "date": item["schedule"]["anchor_date"], "items": split["items"], "from": split["from"], "to": split["to"],
        "month": paying[0] if paying else None, "months": max(1, len(paying)), "people": people,
        "last": last,
        # Paid already, so the forecast doesn't take it off the balance again.
        "bought": event_key(item) in marked,
        # Too big for the months chosen: it runs on, or never gets covered.
        "runs_over": last > split["to"], "short": max(0.0, round(item["amount"] - covered, 2)),
        "finished": last < today.isoformat() and (item["schedule"]["anchor_date"] or "") < today.isoformat(),
    }


def view(inp, today):
    topups, months = project(inp, today)
    buys = [describe(i, topups, today, inp["marked"]) for i in inp["items"] if i.get("split")]
    buys.sort(key=lambda b: (b["date"] or "", b["id"]))
    return {
        "today": today.isoformat(),
        "people": [{"id": p["id"], "name": p["name"], "wants_share": p.get("wants_share") or 0.0} for p in spenders(inp)],
        "months": months,
        "open_months": [m["key"] for m in open_months(topups, months, today.isoformat())],
        "topups": topups,
        "buys": buys,
    }

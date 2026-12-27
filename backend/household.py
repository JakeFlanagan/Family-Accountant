"""One budget for the whole household.

Everyone's income goes into one pot and is split by the household's
percentages (Needs / Wants / Savings). Every bill keeps who it's for (its
profile) and which account pays it, so each person's share can be seen.

Shared Wants come off the top: anything that belongs to the household (or to
someone without a share, like a child) is paid before the Wants pot is split.
Then each person gets their share of what's left, their own Wants items
(subscriptions) come out of that share, and the rest is what their spending
card gets.

Amounts are compared per month. Something paid every 4 weeks lands 13 times a
year, so it counts as 13/12 of a payment each month.
"""

import json

BUCKETS = ("needs", "wants", "savings")


def per_month(amount, schedule):
    """Monthly equivalent of an amount on a schedule."""
    kind = (schedule or {}).get("type")
    if kind == "interval_weeks":
        weeks = (schedule.get("interval_weeks") or 1)
        return amount * 52 / 12 / weeks
    if kind == "once":
        return 0.0
    # Day of month, nth weekday of month, or undated (a monthly allowance).
    return amount


def _r(x):
    return round(x + 0.0, 2)


def household_profile(profiles):
    return next((p for p in profiles if p["kind"] == "household"), None)


def enabled(profiles):
    """The household budget is on once anyone has a share of the Wants."""
    return any((p.get("wants_share") or 0) > 0 for p in profiles)


def household_budget(profiles, settings, income, items):
    house = household_profile(profiles)
    s = settings[house["id"]] if house else None
    total = sum(per_month(i["amount"], i["schedule"]) for i in income)
    pcts = {b: (s[f"{b}_pct"] if s else 0.0) for b in BUCKETS}
    labels = {b: (s[f"{b}_label"] if s else b.capitalize()) for b in BUCKETS}

    monthly = [{**it, "monthly": per_month(it["amount"], it["schedule"])} for it in items]
    buckets = {}
    for b in BUCKETS:
        planned = sum(it["monthly"] for it in monthly if it["bucket"] == b)
        target = total * pcts[b]
        buckets[b] = {
            "label": labels[b], "target_pct": pcts[b], "target": _r(target),
            "planned": _r(planned), "pct": round(planned / total, 4) if total else 0.0,
            "room": _r(target - planned),
        }

    share_of = {p["id"]: p.get("wants_share") or 0.0 for p in profiles}
    shared_wants = sum(it["monthly"] for it in monthly
                       if it["bucket"] == "wants" and not share_of.get(it["profile_id"]))
    wants_pool = max(0.0, total * pcts["wants"] - shared_wants)
    people = []
    for p in profiles:
        mine = [it for it in monthly if it["profile_id"] == p["id"]]
        share = p.get("wants_share") or 0.0
        wants_items = sum(it["monthly"] for it in mine if it["bucket"] == "wants")
        half = wants_pool * share
        people.append({
            "id": p["id"], "name": p["name"], "kind": p["kind"], "wants_share": share,
            "needs": _r(sum(it["monthly"] for it in mine if it["bucket"] == "needs")),
            "wants": _r(wants_items),
            "savings": _r(sum(it["monthly"] for it in mine if it["bucket"] == "savings")),
            "essential": _r(sum(it["monthly"] for it in mine if it.get("essential"))),
            "wants_allowance": _r(half),
            # What's left of their share for their own card once their own
            # Wants items are paid. Only people with a share get a card.
            "card": _r(max(0.0, half - wants_items)) if share > 0 else 0.0,
            "over": _r(wants_items - half) if share > 0 and wants_items > half else 0.0,
        })

    return {
        "enabled": enabled(profiles),
        "income": _r(total),
        "buckets": buckets,
        "essential": _r(sum(it["monthly"] for it in monthly if it.get("essential"))),
        # Wants paid for everyone before the pot is split, and what's split.
        "shared_wants": _r(shared_wants),
        "wants_pool": _r(wants_pool),
        "people": people,
        "reset_profile_id": house["id"] if house else None,
    }


SPLIT_COLS = "split_from, split_to, split_parts, split_items, split_done"


def split_from_row(row):
    """A planned buy's details, or None for an ordinary line. parts is what
    each person puts in by profile id; done is what top-ups before the last
    edit already covered, by profile id and date."""
    if row["bucket"] != "wants" or row["schedule_type"] != "once" or not (row["split_from"] and row["split_to"]):
        return None
    return {
        "from": row["split_from"], "to": row["split_to"],
        "parts": {int(k): v for k, v in json.loads(row["split_parts"]).items()},
        "items": json.loads(row["split_items"]),
        "done": {int(k): v for k, v in json.loads(row["split_done"]).items()},
    }


def repeats(transfer):
    return (transfer.get("schedule") or {}).get("type") not in (None, "once", "none")


def paid_by(items, transfers):
    """Which repeating transfers pay for each bill line, by line id.

    A fixed standing order that names a line is where that line's money is
    set: the line's monthly figure is the order's, so the budget, the
    timeline and the forecast all read the one number typed into the order.
    A top-up that works out its own size (line_weekly) is the other way
    round: it reads its size from the line.
    """
    out = {}
    for t in transfers:
        if not repeats(t):
            continue
        for i in t.get("line_item_ids") or []:
            out.setdefault(i, []).append(t)
    return out


def cover_lines(items, transfers):
    """The bill lines with any amount set by a fixed standing order filled
    in from it, and each line's paid_by list. Returns new dicts."""
    by_line = paid_by(items, transfers)
    out = []
    for it in items:
        row = dict(it)
        ts = by_line.get(it["id"], [])
        row["paid_by"] = [{"id": t["id"], "name": t["name"], "amount_mode": t.get("amount_mode", "fixed")} for t in ts]
        fixed = [t for t in ts if t.get("amount_mode", "fixed") == "fixed"]
        row["from_transfer"] = bool(fixed)
        if fixed:
            row["amount"] = _r(sum(per_month(t["amount"], t["schedule"]) for t in fixed))
            row["schedule"] = {"type": "none", "day": None, "weekday": None, "week_ordinal": None,
                               "interval_weeks": None, "anchor_date": None}
        out.append(row)
    return out

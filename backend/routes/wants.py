"""Planned buys: the Wants page's calendar, preview and saving."""

import json
from datetime import date

from flask import Blueprint, jsonify, request

from backend import household as hh
from backend import schedule as sched_mod
from backend import wants
from backend.db import get_connection
from backend.routes.accounts import parse_account_id
from backend.state import load_inputs

wants_bp = Blueprint("wants", __name__)

MAX_MONTHS = 6


def _money(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1e7:
        return None
    return round(float(value), 2)


def _build(conn, data, existing=None):
    """The buy a request describes, put into the household's figures.

    Returns (inputs with the buy in them, the buy's line, error).
    """
    today = date.today()
    inp = load_inputs(conn, today)
    if not isinstance(data, dict):
        return None, None, "invalid request body"
    name = str(data.get("name") or "").strip()
    if not name:
        return None, None, "give it a name"
    raw = data.get("items")
    if not isinstance(raw, list) or not raw or len(raw) > 50:
        return None, None, "add at least one thing to buy"
    items = []
    for r in raw:
        amount = _money(r.get("amount")) if isinstance(r, dict) else None
        if not amount:
            return None, None, "each thing needs a price"
        items.append({"name": str(r.get("name") or "").strip() or name, "amount": amount})
    total = round(sum(i["amount"] for i in items), 2)
    try:
        day = date.fromisoformat(data.get("date") or "").isoformat()
    except (TypeError, ValueError):
        return None, None, "choose the day you'll buy it"

    names = {p["id"]: p["name"] for p in wants.spenders(inp)}
    raw_parts = data.get("parts")
    if not isinstance(raw_parts, dict):
        return None, None, "choose who's paying"
    parts = {}
    for key, value in raw_parts.items():
        amount = _money(value)
        if not str(key).isdigit() or int(key) not in names or amount is None:
            return None, None, "each person paying needs weekly spending money and an amount"
        if amount:
            parts[int(key)] = amount
    if not parts:
        return None, None, "choose who's paying"
    gap = round(total - sum(parts.values()), 2)
    if gap:
        return None, None, f"the parts add up to £{abs(gap):,.2f} {'less' if gap > 0 else 'more'} than the price"

    months = data.get("months", 1)
    if not isinstance(months, int) or isinstance(months, bool) or not 1 <= months <= MAX_MONTHS:
        return None, None, f"spread it over 1 to {MAX_MONTHS} months"

    topups, all_months = wants.project(inp, today)
    old = existing["split"] if existing else None
    # Top-ups already sent keep what they covered; only later ones can change.
    done = {}
    for t in topups:
        if old and t["sent"] and existing["id"] in t["buys"]:
            done.setdefault(t["profile_id"], {})[t["date"]] = t["buys"][existing["id"]]
    for pid, days in done.items():
        paid = round(sum(days.values()), 2)
        if parts.get(pid, 0) < paid:
            return None, None, f"{names.get(pid, 'someone')} has already put in £{paid:,.2f}"
    since = min(old["from"], today.isoformat()) if old else today.isoformat()
    span = wants.window(topups, all_months, data.get("month"), months, since)
    if not span:
        return None, None, "choose a month with spending money still to come"
    if done:
        span = (min(span[0], min(d for days in done.values() for d in days)), span[1])

    account_id, error = parse_account_id(conn, data)
    if error:
        return None, None, error
    house = hh.household_profile(inp["profiles"])
    line = {
        "id": existing["id"] if existing else 0, "profile_id": house["id"], "bucket": "wants", "name": name,
        "amount": total, "account_id": account_id, "essential": 0, "status": "normal", "show_on_board": 0,
        "schedule": sched_mod.normalize_schedule({"type": "once", "anchor_date": day}),
        "split": {"from": span[0], "to": span[1], "parts": parts, "items": items, "done": done},
    }
    inp["items"] = [i for i in inp["items"] if i["id"] != line["id"]] + [line]
    return inp, line, None


def _existing(conn, item_id):
    inp = load_inputs(conn, date.today())
    return next((i for i in inp["items"] if i["id"] == item_id and i.get("split")), None)


def _view(conn):
    return wants.view(load_inputs(conn, date.today()), date.today())


@wants_bp.route("/api/wants", methods=["GET"])
def get_wants():
    return jsonify(_view(get_connection()))


@wants_bp.route("/api/wants/preview", methods=["POST"])
def preview():
    """What a buy would leave everyone each week, without saving it."""
    conn = get_connection()
    data = request.get_json(silent=True)
    existing = _existing(conn, data.get("id")) if isinstance(data, dict) and data.get("id") else None
    inp, line, error = _build(conn, data, existing)
    if error:
        return jsonify({"error": error}), 400
    today = date.today()
    topups, _ = wants.project(inp, today)
    buy = wants.describe(line, topups, today)
    rows = [{**t, "buys": None, "this": t["buys"].get(line["id"], 0.0)} for t in topups
            if buy["from"] <= t["date"] <= buy["last"] and t["profile_id"] in line["split"]["parts"]]
    return jsonify({"buy": buy, "topups": rows})


def _values(line):
    split = line["split"]
    return (line["name"], line["amount"], line["account_id"], line["schedule"]["anchor_date"], split["from"], split["to"],
            json.dumps(split["parts"]), json.dumps(split["items"]), json.dumps(split["done"]))


def _mark_bought(conn, line, bought):
    """Bought already means its payment is in the balance, like marking any
    other payment as gone out. Clears an old mark if the day has changed."""
    conn.execute("DELETE FROM event_overrides WHERE key LIKE ?", (f"line_item:{line['id']}:%",))
    if bought:
        conn.execute("INSERT INTO event_overrides (key) VALUES (?)", (wants.event_key(line),))


@wants_bp.route("/api/wants", methods=["POST"])
def create():
    conn = get_connection()
    data = request.get_json(silent=True)
    _, line, error = _build(conn, data)
    if error:
        return jsonify({"error": error}), 400
    cursor = conn.execute(
        "INSERT INTO line_items (name, amount, account_id, anchor_date, split_from, split_to, split_parts, split_items, "
        "split_done, profile_id, bucket, schedule_type) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'wants', 'once')",
        (*_values(line), line["profile_id"]),
    )
    _mark_bought(conn, {**line, "id": cursor.lastrowid}, data.get("bought") is True)
    conn.commit()
    return jsonify(_view(conn)), 201


@wants_bp.route("/api/wants/<int:item_id>", methods=["PUT"])
def update(item_id):
    conn = get_connection()
    existing = _existing(conn, item_id)
    if not existing:
        return jsonify({"error": "planned buy not found"}), 404
    data = request.get_json(silent=True)
    _, line, error = _build(conn, data, existing)
    if error:
        return jsonify({"error": error}), 400
    conn.execute(
        "UPDATE line_items SET name = ?, amount = ?, account_id = ?, anchor_date = ?, split_from = ?, split_to = ?, "
        "split_parts = ?, split_items = ?, split_done = ? WHERE id = ?",
        (*_values(line), item_id),
    )
    if isinstance(data.get("bought"), bool):
        _mark_bought(conn, line, data["bought"])
    conn.commit()
    return jsonify(_view(conn))


@wants_bp.route("/api/wants/<int:item_id>", methods=["DELETE"])
def delete(item_id):
    conn = get_connection()
    gone = conn.execute("DELETE FROM line_items WHERE id = ? AND split_from IS NOT NULL", (item_id,)).rowcount
    if gone:
        conn.execute("DELETE FROM event_overrides WHERE key LIKE ?", (f"line_item:{item_id}:%",))
    conn.commit()
    if not gone:
        return jsonify({"error": "planned buy not found"}), 404
    return jsonify(_view(conn))

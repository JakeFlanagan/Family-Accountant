from datetime import date

from flask import Blueprint, jsonify, request

from backend.db import get_connection
from backend.routes.accounts import parse_account_id
from backend import schedule as sched_mod
from backend.overview import next_moving
from backend import household as hh
from backend.routes.transfers import fetch_transfers, serialize as serialize_transfer

line_items_bp = Blueprint("line_items", __name__)

_COLUMNS = (
    "id, bucket, name, amount, status, schedule_type, schedule_day, "
    "weekday, week_ordinal, interval_weeks, anchor_date, show_on_board, account_id, essential, profile_id, "
    + hh.SPLIT_COLS
)
_DEFAULT_SCHEDULE = {"type": "none"}


def serialize_item(item, today=None):
    """One bill line for the browser. item has its schedule (and, once
    cover_lines has run, its paid_by list and any amount set by a standing
    order)."""
    sched = item["schedule"]
    if sched["type"] == "none":
        next_date = None
    else:
        # A one-off that has already happened has no next date.
        nxt = next_moving(sched, today or date.today())
        next_date = nxt.isoformat() if nxt else None
    return {
        "id": item["id"], "bucket": item["bucket"], "name": item["name"], "amount": item["amount"],
        "status": item["status"], "schedule": sched, "next_date": next_date,
        "show_on_board": bool(item.get("show_on_board")),
        "account_id": item["account_id"],
        "essential": bool(item["essential"]),
        "profile_id": item["profile_id"],
        "paid_by": item.get("paid_by", []),
        "from_transfer": bool(item.get("from_transfer")),
        "planned_buy": bool(item.get("split")),
    }


def _load(conn, where, params):
    """Bill lines as every page sees them: a line paid by a standing order
    carries the order's figure."""
    rows = conn.execute(f"SELECT {_COLUMNS} FROM line_items WHERE {where}", params).fetchall()
    items = [{**dict(r), "schedule": sched_mod.schedule_from_row(r), "split": hh.split_from_row(r)} for r in rows]
    transfers = [serialize_transfer(t) for t in fetch_transfers(conn)]
    return [serialize_item(i) for i in hh.cover_lines(items, transfers)]


def _resolve_schedule_and_board(data):
    # Savings are assignments, not bills/purchases - they never carry a due
    # date or appear on the notice board, regardless of what's submitted.
    if data["bucket"] == "savings":
        return sched_mod.normalize_schedule(_DEFAULT_SCHEDULE), 0
    sched = sched_mod.normalize_schedule(data.get("schedule") or _DEFAULT_SCHEDULE)
    show_on_board = 1 if data.get("show_on_board") else 0
    return sched, show_on_board


def _validate(data):
    if not isinstance(data, dict):
        return "invalid request body"
    if not str(data.get("name") or "").strip():
        return "name is required"
    amount = data.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount != amount:
        return "amount is required"
    return None


def _sort_key(item):
    # Dated items first, soonest to furthest; undated ones fall to the bottom
    # in alphabetical order.
    if item["next_date"]:
        return (0, item["next_date"], item["name"].lower())
    return (1, "", item["name"].lower())


@line_items_bp.route("/api/profiles/<int:profile_id>/line_items", methods=["GET"])
def list_line_items(profile_id):
    conn = get_connection()
    items = _load(conn, "profile_id = ? ORDER BY bucket, id", (profile_id,))
    conn.close()
    return jsonify(sorted(items, key=_sort_key))


@line_items_bp.route("/api/profiles/<int:profile_id>/line_items", methods=["POST"])
def create_line_item(profile_id):
    data = request.get_json(silent=True)
    error = _validate(data)
    if error:
        return jsonify({"error": error}), 400
    status = data.get("status", "normal")
    sched, show_on_board = _resolve_schedule_and_board(data)
    conn = get_connection()
    account_id, error = parse_account_id(conn, data)
    if error:
        conn.close()
        return jsonify({"error": error}), 400
    cursor = conn.execute(
        "INSERT INTO line_items (profile_id, bucket, name, amount, status, schedule_type, schedule_day, "
        "weekday, week_ordinal, interval_weeks, anchor_date, show_on_board, account_id, essential) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (profile_id, data["bucket"], data["name"], data["amount"], status,
         sched["type"], sched["day"], sched["weekday"], sched["week_ordinal"],
         sched["interval_weeks"], sched["anchor_date"], show_on_board, account_id,
         1 if data.get("essential") else 0),
    )
    conn.commit()
    new_id = cursor.lastrowid
    item = _load(conn, "id = ?", (new_id,))[0]
    conn.close()
    return jsonify(item), 201


@line_items_bp.route("/api/profiles/<int:profile_id>/line_items/<int:item_id>", methods=["PUT"])
def update_line_item(profile_id, item_id):
    data = request.get_json(silent=True)
    error = _validate(data)
    if error:
        return jsonify({"error": error}), 400
    status = data.get("status", "normal")
    sched, show_on_board = _resolve_schedule_and_board(data)
    conn = get_connection()
    account_id, error = parse_account_id(conn, data)
    if error:
        conn.close()
        return jsonify({"error": error}), 400
    # Its price is made up of what each person puts in, so it's edited as a whole.
    if conn.execute("SELECT 1 FROM line_items WHERE id = ? AND split_from IS NOT NULL", (item_id,)).fetchone():
        conn.close()
        return jsonify({"error": "this is a planned buy: change it on the Wants page"}), 409
    conn.execute(
        "UPDATE line_items SET bucket = ?, name = ?, amount = ?, status = ?, schedule_type = ?, "
        "schedule_day = ?, weekday = ?, week_ordinal = ?, interval_weeks = ?, anchor_date = ?, "
        "show_on_board = ?, account_id = ?, essential = ? WHERE id = ? AND profile_id = ?",
        (data["bucket"], data["name"], data["amount"], status,
         sched["type"], sched["day"], sched["weekday"], sched["week_ordinal"],
         sched["interval_weeks"], sched["anchor_date"], show_on_board, account_id,
         1 if data.get("essential") else 0, item_id, profile_id),
    )
    # Changing who a bill is for moves it to that person.
    new_owner = data.get("profile_id")
    if isinstance(new_owner, int) and not isinstance(new_owner, bool) and new_owner != profile_id:
        if conn.execute("SELECT 1 FROM profiles WHERE id = ?", (new_owner,)).fetchone():
            conn.execute("UPDATE line_items SET profile_id = ? WHERE id = ? AND profile_id = ?",
                         (new_owner, item_id, profile_id))
    conn.commit()
    found = _load(conn, "id = ?", (item_id,))
    conn.close()
    if not found:
        return jsonify({"error": "line not found"}), 404
    return jsonify(found[0])


@line_items_bp.route("/api/profiles/<int:profile_id>/line_items/<int:item_id>", methods=["DELETE"])
def delete_line_item(profile_id, item_id):
    conn = get_connection()
    conn.execute("DELETE FROM line_items WHERE id = ? AND profile_id = ?", (item_id, profile_id))
    conn.commit()
    conn.close()
    return "", 204

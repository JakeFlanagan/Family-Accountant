import json
from datetime import date

from flask import Blueprint, jsonify, request

from backend import schedule as sched_mod
from backend.overview import account_label, next_moving
from backend.db import get_connection

transfers_bp = Blueprint("transfers", __name__)

SCHEDULE_TYPES = ("monthday", "weekday_ordinal", "interval_weeks", "once")
# fixed: the stored amount. wants_weekly: what's left of the receiver's Wants
# for their pay cycle, spread over the days to their next payday, times 7.
# line_weekly: the monthly total of the named bill lines (food, fuel), spread
# the same way.
AMOUNT_MODES = ("fixed", "wants_weekly", "line_weekly")
_SCHED = "t.schedule_type, t.schedule_day, t.weekday, t.week_ordinal, t.interval_weeks, t.anchor_date"
_SELECT = (
    f"SELECT t.id, t.name, t.amount, t.amount_mode, t.line_item_ids, t.by_hand, ta.private AS to_private, t.from_account_id, t.to_account_id, {_SCHED}, "
    "fa.profile_id AS from_profile_id, ta.profile_id AS to_profile_id, "
    "fp.name AS from_owner, fa.name AS from_account, tp.name AS to_owner, ta.name AS to_account "
    "FROM transfers t "
    "JOIN accounts fa ON fa.id = t.from_account_id JOIN profiles fp ON fp.id = fa.profile_id "
    "JOIN accounts ta ON ta.id = t.to_account_id JOIN profiles tp ON tp.id = ta.profile_id "
)


def serialize(row, today=None):
    # Account names follow the one rule every page uses ("Household Current").
    from_name = account_label({"owner": row["from_owner"], "name": row["from_account"]})
    to_name = account_label({"owner": row["to_owner"], "name": row["to_account"]})
    sched = sched_mod.schedule_from_row(row)
    nxt = next_moving(sched, today or date.today(), shift=not row["by_hand"])
    return {
        "id": row["id"],
        "name": row["name"] or f"To {to_name}",
        "custom_name": row["name"],
        "amount": row["amount"],
        "amount_mode": row["amount_mode"],
        "by_hand": bool(row["by_hand"]),
        "line_item_ids": json.loads(row["line_item_ids"] or "[]"),
        "to_private": bool(row["to_private"]),
        "from_account_id": row["from_account_id"],
        "to_account_id": row["to_account_id"],
        "from_profile_id": row["from_profile_id"],
        "to_profile_id": row["to_profile_id"],
        "from_name": from_name,
        "to_name": to_name,
        "schedule": sched,
        "next_date": nxt.isoformat() if nxt else None,
    }


def fetch_transfers(conn):
    return conn.execute(_SELECT + "ORDER BY t.id").fetchall()


def _validate(conn, data):
    if not isinstance(data, dict):
        return None, "invalid request body"
    mode = data.get("amount_mode") or "fixed"
    if mode not in AMOUNT_MODES:
        return None, "amount_mode must be one of " + ", ".join(AMOUNT_MODES)
    amount = data.get("amount")
    if mode != "fixed" and amount in (None, ""):
        amount = 0
    elif isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount != amount or amount <= 0:
        return None, "amount must be more than zero"
    ids = []
    for key in ("from_account_id", "to_account_id"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            return None, f"{key} is required"
        if not conn.execute("SELECT 1 FROM accounts WHERE id = ?", (value,)).fetchone():
            return None, "account not found"
        ids.append(value)
    if ids[0] == ids[1]:
        return None, "from and to must be different accounts"
    raw = data.get("schedule") or {}
    if raw.get("type") not in SCHEDULE_TYPES:
        return None, "schedule type must be one of " + ", ".join(SCHEDULE_TYPES)
    sched = sched_mod.normalize_schedule(raw)
    if sched["type"] in ("once", "interval_weeks"):
        try:
            date.fromisoformat(sched["anchor_date"] or "")
        except ValueError:
            return None, "a start date is required"
    if sched["type"] == "monthday" and not isinstance(sched["day"], int):
        return None, "day of month is required"
    if mode != "fixed" and sched["type"] == "once":
        return None, "a worked-out amount needs a repeating schedule"
    line_ids = []
    raw_ids = data.get("line_item_ids") or []
    if mode == "wants_weekly":
        raw_ids = []
    if not isinstance(raw_ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in raw_ids):
        return None, "line_item_ids is a list of bill line ids"
    if mode == "line_weekly" and not raw_ids:
        return None, "choose the bill lines this top-up pays for"
    if raw_ids:
        if sched["type"] == "once":
            return None, "a one-off move can't stand in for a budget line"
        if mode == "fixed" and len(set(raw_ids)) > 1:
            return None, "a fixed amount can count as one budget line"
        found = conn.execute(
            f"SELECT COUNT(*) FROM line_items WHERE id IN ({','.join('?' * len(raw_ids))})", raw_ids
        ).fetchone()[0]
        if found != len(set(raw_ids)):
            return None, "bill line not found"
        line_ids = sorted(set(raw_ids))
        # A line is set either by standing orders or by itself, never both:
        # a worked-out top-up reading a line that a fixed order sets would
        # pay for the same money twice.
        others = conn.execute(
            "SELECT id, amount_mode, line_item_ids FROM transfers WHERE id != ? AND schedule_type != 'once'",
            (data.get("_id") or 0,),
        ).fetchall()
        for o in others:
            shared = set(json.loads(o["line_item_ids"] or "[]")) & set(line_ids)
            if shared and (o["amount_mode"] == "fixed") != (mode == "fixed"):
                return None, "that line is already paid by a transfer that works its amount out the other way"
    return {
        "name": str(data.get("name") or "").strip(),
        "amount": round(float(amount), 2),
        "amount_mode": mode,
        "line_item_ids": json.dumps(line_ids),
        "by_hand": 1 if data.get("by_hand") else 0,
        "from_account_id": ids[0],
        "to_account_id": ids[1],
        "sched": sched,
    }, None


def _params(v):
    s = v["sched"]
    return (v["name"], v["amount"], v["amount_mode"], v["line_item_ids"], v["from_account_id"], v["to_account_id"],
            s["type"], s["day"], s["weekday"], s["week_ordinal"], s["interval_weeks"], s["anchor_date"], v["by_hand"])


def _one(conn, transfer_id):
    row = conn.execute(_SELECT + "WHERE t.id = ?", (transfer_id,)).fetchone()
    return serialize(row) if row else None


@transfers_bp.route("/api/transfers", methods=["GET"])
def list_transfers():
    conn = get_connection()
    rows = [serialize(r) for r in fetch_transfers(conn)]
    conn.close()
    rows.sort(key=lambda r: (r["next_date"] is None, r["next_date"] or "", r["name"].lower()))
    return jsonify(rows)


@transfers_bp.route("/api/transfers", methods=["POST"])
def create_transfer():
    conn = get_connection()
    v, error = _validate(conn, request.get_json(silent=True))
    if error:
        conn.close()
        return jsonify({"error": error}), 400
    cur = conn.execute(
        "INSERT INTO transfers (name, amount, amount_mode, line_item_ids, from_account_id, to_account_id, schedule_type, "
        "schedule_day, weekday, week_ordinal, interval_weeks, anchor_date, by_hand) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        _params(v),
    )
    conn.commit()
    out = _one(conn, cur.lastrowid)
    conn.close()
    return jsonify(out), 201


@transfers_bp.route("/api/transfers/<int:transfer_id>", methods=["PUT"])
def update_transfer(transfer_id):
    conn = get_connection()
    body = request.get_json(silent=True)
    if isinstance(body, dict):
        body = {**body, "_id": transfer_id}
    v, error = _validate(conn, body)
    if error:
        conn.close()
        return jsonify({"error": error}), 400
    conn.execute(
        "UPDATE transfers SET name = ?, amount = ?, amount_mode = ?, line_item_ids = ?, from_account_id = ?, to_account_id = ?, schedule_type = ?, "
        "schedule_day = ?, weekday = ?, week_ordinal = ?, interval_weeks = ?, anchor_date = ?, by_hand = ? WHERE id = ?",
        (*_params(v), transfer_id),
    )
    conn.commit()
    out = _one(conn, transfer_id)
    conn.close()
    if not out:
        return jsonify({"error": "transfer not found"}), 404
    return jsonify(out)


@transfers_bp.route("/api/transfers/<int:transfer_id>", methods=["DELETE"])
def delete_transfer(transfer_id):
    conn = get_connection()
    conn.execute("DELETE FROM transfers WHERE id = ?", (transfer_id,))
    conn.commit()
    conn.close()
    return "", 204

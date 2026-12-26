import json
from datetime import date, timedelta

from flask import Blueprint, jsonify, request

from backend import reconcile
from backend.db import get_connection
from backend.state import build_state

overview_bp = Blueprint("overview", __name__)


@overview_bp.route("/api/state", methods=["GET"])
def get_state():
    """The whole picture in one go: every page can read from this."""
    days, months, error = _window()
    if error:
        return error
    conn = get_connection()
    out = build_state(conn, date.today(), days, months)
    conn.close()
    return jsonify(out)


def _window():
    try:
        days = int(request.args.get("days", 14))
        months = int(request.args.get("months", 12))
    except ValueError:
        return 0, 0, (jsonify({"error": "days and months must be whole numbers"}), 400)
    return max(1, min(days, 120)), max(1, min(months, 60)), None


@overview_bp.route("/api/overview", methods=["GET"])
def get_overview():
    days, _, error = _window()
    if error:
        return error
    conn = get_connection()
    out = build_state(conn, date.today(), days, parts=("overview",))
    conn.close()
    return jsonify(out["overview"])


@overview_bp.route("/api/matches", methods=["POST"])
def create_match():
    """Match a planned item to the transaction(s) that paid it. With
    remember, transactions like it on that account count from now on."""
    body = request.get_json(silent=True) or {}
    key = str(body.get("key") or "").strip()
    source = reconcile.parse_event_key(key)
    if not source:
        return jsonify({"error": "key isn't a planned item"}), 400
    ids = body.get("transaction_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        return jsonify({"error": "transaction_ids is a list of ids"}), 400
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, account_id, description FROM transactions WHERE id IN (%s)" % ",".join("?" * len(ids)), ids,
    ).fetchall()
    if len(rows) != len(set(ids)):
        conn.close()
        return jsonify({"error": "transaction not found"}), 404
    conn.execute("INSERT OR REPLACE INTO manual_matches (key, transaction_ids) VALUES (?, ?)", (key, json.dumps(ids)))
    conn.execute("DELETE FROM dismissals WHERE key = ?", (key,))
    if body.get("remember", True):
        for r in rows:
            conn.execute(
                "INSERT OR IGNORE INTO match_rules (source_type, source_id, leg, account_id, pattern) "
                "VALUES (?, ?, ?, ?, ?)",
                (*source, r["account_id"], " ".join(reconcile.pattern_words(r["description"]))),
            )
    conn.commit()
    conn.close()
    return "", 204


@overview_bp.route("/api/matches", methods=["DELETE"])
def delete_match():
    key = str((request.get_json(silent=True) or {}).get("key") or "").strip()
    conn = get_connection()
    conn.execute("DELETE FROM manual_matches WHERE key = ?", (key,))
    conn.commit()
    conn.close()
    return "", 204


@overview_bp.route("/api/dismissals", methods=["POST"])
def dismiss():
    key = str((request.get_json(silent=True) or {}).get("key") or "").strip()
    if not key or len(key) > 200:
        return jsonify({"error": "key is required"}), 400
    conn = get_connection()
    conn.execute("INSERT OR IGNORE INTO dismissals (key) VALUES (?)", (key,))
    conn.commit()
    conn.close()
    return "", 204


@overview_bp.route("/api/events/done", methods=["POST", "DELETE"])
def mark_done():
    """Mark one planned payment as already gone through (POST) or undo it
    (DELETE), for when the bank's data is behind."""
    key = str((request.get_json(silent=True) or {}).get("key") or "").strip()
    if not reconcile.parse_event_key(key):
        return jsonify({"error": "key isn't a planned item"}), 400
    conn = get_connection()
    if request.method == "POST":
        conn.execute("INSERT OR IGNORE INTO event_overrides (key) VALUES (?)", (key,))
    else:
        conn.execute("DELETE FROM event_overrides WHERE key = ?", (key,))
    conn.commit()
    conn.close()
    return "", 204

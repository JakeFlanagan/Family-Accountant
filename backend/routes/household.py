from flask import Blueprint, jsonify, request

from datetime import date

from backend.db import get_connection
from backend.state import build_state

household_bp = Blueprint("household", __name__)


@household_bp.route("/api/household", methods=["GET"])
def get_household():
    """The one household budget, plus every income and bill line with its
    monthly figure, for the Budget page."""
    conn = get_connection()
    out = build_state(conn, date.today(), parts=("household",))
    conn.close()
    return jsonify(out["household"])


@household_bp.route("/api/household/shares", methods=["PUT"])
def set_shares():
    """{"shares": {"<profile id>": 0.5, ...}}; shares are fractions and must add up to 1 or less."""
    data = request.get_json(silent=True) or {}
    shares = data.get("shares")
    if not isinstance(shares, dict):
        return jsonify({"error": "shares must be an object of profile id to fraction"}), 400
    clean = {}
    for key, value in shares.items():
        try:
            pid = int(key)
        except (TypeError, ValueError):
            return jsonify({"error": "unknown person"}), 400
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            return jsonify({"error": "each share must be between 0 and 1"}), 400
        clean[pid] = round(float(value), 4)
    if sum(clean.values()) > 1.0001:
        return jsonify({"error": "shares add up to more than 100%"}), 400
    conn = get_connection()
    known = {r["id"] for r in conn.execute("SELECT id FROM profiles").fetchall()}
    if not set(clean) <= known:
        conn.close()
        return jsonify({"error": "unknown person"}), 400
    for pid, value in clean.items():
        conn.execute("UPDATE profiles SET wants_share = ? WHERE id = ?", (value, pid))
    conn.commit()
    conn.close()
    return get_household()

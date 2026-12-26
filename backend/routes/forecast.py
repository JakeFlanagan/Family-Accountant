from datetime import date

from flask import Blueprint, jsonify, request

from backend.db import get_connection
from backend.state import build_state

forecast_bp = Blueprint("forecast", __name__)


@forecast_bp.route("/api/forecast", methods=["GET"])
def get_forecast():
    try:
        months = int(request.args.get("months", 12))
    except ValueError:
        return jsonify({"error": "months must be a whole number"}), 400
    conn = get_connection()
    out = build_state(conn, date.today(), months=months, parts=("forecast",))
    conn.close()
    return jsonify(out["forecast"])

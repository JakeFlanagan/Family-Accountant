import re
from datetime import date, datetime

from flask import Blueprint, jsonify, request

from backend.db import get_connection

accounts_bp = Blueprint("accounts", __name__)

ROLES = ("income", "bills", "spending", "savings", "other")
DETAIL_FIELDS = ("holder", "sort_code", "account_number", "card_last4", "card_expiry")
_COLUMNS = (
    "a.id, a.profile_id, p.name AS owner, a.name, a.role, a.bank, a.balance, a.balance_updated, a.sort_order, "
    "a.connection_id, a.balance_source, a.txn_through, a.private, a.bank_balance, a.override_at, "
    "a.holder, a.sort_code, a.account_number, a.card_last4, a.card_expiry, "
    "(SELECT MAX(t.date) FROM transactions t WHERE t.account_id = a.id) AS data_through"
)
_ROLE_ORDER = "CASE a.role WHEN 'income' THEN 0 WHEN 'bills' THEN 1 WHEN 'spending' THEN 2 WHEN 'savings' THEN 3 ELSE 4 END"


def fetch_accounts(conn, profile_id=None):
    sql = (
        f"SELECT {_COLUMNS} FROM accounts a JOIN profiles p ON p.id = a.profile_id "
        + ("WHERE a.profile_id = ? " if profile_id is not None else "")
        + f"ORDER BY CASE p.kind WHEN 'household' THEN 1 ELSE 0 END, p.name COLLATE NOCASE, "
        f"{_ROLE_ORDER}, a.sort_order, a.name COLLATE NOCASE"
    )
    params = (profile_id,) if profile_id is not None else ()
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def parse_account_id(conn, data):
    """Read an optional account_id from a request body.

    Any profile's item may point at any account (a joint bill can leave from
    Sam's account), so only existence is checked. Returns (id_or_None, error).
    """
    account_id = (data or {}).get("account_id")
    if account_id in (None, ""):
        return None, None
    if isinstance(account_id, bool) or not isinstance(account_id, int):
        return None, "account_id must be an integer"
    if not conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone():
        return None, "account not found"
    return account_id, None


def _digits(value):
    return re.sub(r"[\s-]", "", str(value or ""))


def _details(data, out):
    """Account and card reference details. Only a card's last four digits are
    kept: a full number or a CVV is refused rather than stored."""
    if "holder" in data:
        holder = str(data["holder"] or "").strip()
        if len(holder) > 100:
            return "holder name is too long"
        out["holder"] = holder
    if "sort_code" in data:
        sc = _digits(data["sort_code"])
        if sc and not re.fullmatch(r"\d{6}", sc):
            return "sort code is six digits"
        out["sort_code"] = f"{sc[0:2]}-{sc[2:4]}-{sc[4:6]}" if sc else ""
    if "account_number" in data:
        num = _digits(data["account_number"])
        if num and not re.fullmatch(r"\d{6,10}", num):
            return "account number is 6 to 10 digits"
        out["account_number"] = num
    if "card_last4" in data:
        last4 = _digits(data["card_last4"])
        if last4 and not re.fullmatch(r"\d{4}", last4):
            return "only the last 4 digits of a card are kept"
        out["card_last4"] = last4
    if "card_expiry" in data:
        raw = str(data["card_expiry"] or "").strip()
        expiry = ""
        if raw:
            m = re.fullmatch(r"(\d{1,2})\s*/\s*(\d{2}|\d{4})", raw) or re.fullmatch(r"(\d{4})-(\d{2})", raw)
            if not m:
                return "card expiry is MM/YY"
            if "-" in raw:
                year, month = int(m.group(1)), int(m.group(2))
            else:
                month, year = int(m.group(1)), int(m.group(2))
                year += 2000 if year < 100 else 0
            if not 1 <= month <= 12:
                return "card expiry is MM/YY"
            expiry = f"{year:04d}-{month:02d}"
        out["card_expiry"] = expiry
    return None


def _validate(data, partial=False):
    if not isinstance(data, dict):
        return None, "invalid request body"
    out = {}
    if not partial or "name" in data:
        name = str(data.get("name") or "").strip()
        if not name:
            return None, "name is required"
        out["name"] = name
    if not partial or "role" in data:
        role = data.get("role", "other")
        if role not in ROLES:
            return None, f"role must be one of {', '.join(ROLES)}"
        out["role"] = role
    if "bank" in data or not partial:
        out["bank"] = str(data.get("bank") or "").strip()
    if "balance" in data or not partial:
        balance = data.get("balance", 0)
        if isinstance(balance, bool) or not isinstance(balance, (int, float)) or balance != balance:
            return None, "balance must be a number"
        out["balance"] = round(float(balance), 2)
    if "private" in data:
        out["private"] = 1 if data["private"] else 0
    if "profile_id" in data:
        if not isinstance(data["profile_id"], int) or isinstance(data["profile_id"], bool):
            return None, "profile_id must be an integer"
        out["profile_id"] = data["profile_id"]
    error = _details(data, out)
    if error:
        return None, error
    return out, None


def _get(conn, account_id):
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM accounts a JOIN profiles p ON p.id = a.profile_id WHERE a.id = ?",
        (account_id,),
    ).fetchone()
    return dict(rows) if rows else None


@accounts_bp.route("/api/accounts", methods=["GET"])
def list_accounts():
    conn = get_connection()
    rows = fetch_accounts(conn)
    conn.close()
    return jsonify(rows)


@accounts_bp.route("/api/profiles/<int:profile_id>/accounts", methods=["POST"])
def create_account(profile_id):
    data, error = _validate(request.get_json(silent=True))
    if error:
        return jsonify({"error": error}), 400
    conn = get_connection()
    if not conn.execute("SELECT 1 FROM profiles WHERE id = ?", (profile_id,)).fetchone():
        conn.close()
        return jsonify({"error": "profile not found"}), 404
    cursor = conn.execute(
        "INSERT INTO accounts (profile_id, name, role, bank, balance, balance_updated, private) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (profile_id, data["name"], data["role"], data["bank"], data["balance"], date.today().isoformat(),
         data.get("private", 0)),
    )
    extra = {k: data[k] for k in DETAIL_FIELDS if k in data}
    if extra:
        conn.execute(f"UPDATE accounts SET {', '.join(f'{k} = ?' for k in extra)} WHERE id = ?",
                     (*extra.values(), cursor.lastrowid))
    conn.commit()
    row = _get(conn, cursor.lastrowid)
    conn.close()
    return jsonify(row), 201


@accounts_bp.route("/api/accounts/<int:account_id>", methods=["PUT"])
def update_account(account_id):
    data, error = _validate(request.get_json(silent=True), partial=True)
    if error:
        return jsonify({"error": error}), 400
    conn = get_connection()
    current = _get(conn, account_id)
    if not current:
        conn.close()
        return jsonify({"error": "account not found"}), 404
    if "profile_id" in data and not conn.execute(
        "SELECT 1 FROM profiles WHERE id = ?", (data["profile_id"],)
    ).fetchone():
        conn.close()
        return jsonify({"error": "profile not found"}), 404
    if "balance" in data and data["balance"] != current["balance"]:
        data["balance_updated"] = date.today().isoformat()
        if current["connection_id"]:
            data.update(_typed_over_bank(current))
    if data:
        assignments = ", ".join(f"{col} = ?" for col in data)
        conn.execute(f"UPDATE accounts SET {assignments} WHERE id = ?", (*data.values(), account_id))
        conn.commit()
    row = _get(conn, account_id)
    conn.close()
    return jsonify(row)


def _typed_over_bank(current):
    """Fields that mark a linked account's balance as typed in, keeping the
    bank's own figure so a sync only replaces it once the bank moves on."""
    bank = current["bank_balance"] if current["balance_source"] == "override" else current["balance"]
    return {"balance_source": "override", "bank_balance": bank,
            "override_at": datetime.now().isoformat(timespec="minutes")}


@accounts_bp.route("/api/accounts/<int:account_id>/balance", methods=["PUT"])
def confirm_balance(account_id):
    """Set the balance and mark it as checked today, even if unchanged."""
    data, error = _validate(request.get_json(silent=True), partial=True)
    if error or "balance" not in data:
        return jsonify({"error": error or "balance is required"}), 400
    conn = get_connection()
    current = conn.execute(
        "SELECT connection_id, balance, balance_source, bank_balance FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    if current and current["connection_id"]:
        # A linked account: the bank is behind. Keep the typed figure until the
        # bank reports something different from what it says now.
        typed = _typed_over_bank(current)
        conn.execute(
            "UPDATE accounts SET balance = ?, balance_updated = ?, balance_source = ?, "
            "bank_balance = ?, override_at = ? WHERE id = ?",
            (data["balance"], date.today().isoformat(), typed["balance_source"], typed["bank_balance"],
             typed["override_at"], account_id),
        )
    else:
        conn.execute(
            "UPDATE accounts SET balance = ?, balance_updated = ? WHERE id = ?",
            (data["balance"], date.today().isoformat(), account_id),
        )
    conn.commit()
    row = _get(conn, account_id)
    conn.close()
    if not row:
        return jsonify({"error": "account not found"}), 404
    return jsonify(row)


@accounts_bp.route("/api/accounts/<int:account_id>/balance/override", methods=["DELETE"])
def clear_override(account_id):
    """Go back to the bank's own figure."""
    conn = get_connection()
    row = conn.execute(
        "SELECT a.balance_source, a.bank_balance, c.provider FROM accounts a "
        "LEFT JOIN connections c ON c.id = a.connection_id WHERE a.id = ?", (account_id,)
    ).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "account not found"}), 404
    if row["balance_source"] == "override" and row["bank_balance"] is not None:
        conn.execute(
            "UPDATE accounts SET balance = ?, balance_source = ?, override_at = NULL WHERE id = ?",
            (row["bank_balance"], row["provider"] or "manual", account_id),
        )
        conn.commit()
    out = _get(conn, account_id)
    conn.close()
    return jsonify(out)


@accounts_bp.route("/api/accounts/<int:account_id>", methods=["DELETE"])
def delete_account(account_id):
    conn = get_connection()
    conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
    conn.commit()
    conn.close()
    return "", 204

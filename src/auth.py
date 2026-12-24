"""Account operations shared by API clients and the website."""

from flask import abort, g
from werkzeug.security import check_password_hash, generate_password_hash

from .accounts import FormError, database, load_account, password_hash, sign_in, transaction

MAX_CSS_LENGTH = 32_768
MAX_RECOVERY_DAYS = 365


def login_session(form, *, native=False, device=None):
    username = form.get("username", "").strip()
    password = form.get("password", "")
    user = database().execute("""
        SELECT u.id, u.password_hash, d.deadline FROM users u
        LEFT JOIN account_deletions d ON d.user_id = u.id WHERE u.username = ?
    """, (username,)).fetchone()
    if not user:
        # Unknown names should still incur the cost of hashing a password.
        generate_password_hash(password)
    elif check_password_hash(user["password_hash"], password):
        token = sign_in(user["id"], user["password_hash"], user["deadline"], native=native, device=device)
        if token:
            return token, bool(user["deadline"])
    return None, False


def verify_current_password(form):
    row = database().execute("SELECT password_hash FROM users WHERE id = ?", (g.user["id"],)).fetchone()
    if not row or not check_password_hash(row["password_hash"], form.get("current", "")):
        raise FormError("Incorrect current password.")
    return row["password_hash"]


def revoke_member_sessions(db, verified_hash):
    # Recheck both credentials under the write lock before making either account change.
    uid = g.user["id"]
    if not db.execute("""
        SELECT 1 FROM sessions s JOIN users u ON s.user_id = u.id
        WHERE u.id = ? AND u.id != 1 AND u.password_hash = ?
          AND s.digest = ? AND s.expires > CURRENT_TIMESTAMP
    """, (uid, verified_hash, g.session_digest)).fetchone():
        abort(409)
    db.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
    db.execute("DELETE FROM api_tokens WHERE user_id = ?", (uid,))


def change_password(form):
    if g.admin:
        abort(403)
    current = verify_current_password(form)
    hashed = password_hash(form)
    with transaction() as db:
        revoke_member_sessions(db, current)
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hashed, g.user["id"]))
    # The built-in site rotates its HttpOnly cookie. Native apps sign in again.
    if not g.get("native") and not sign_in(g.user["id"], hashed):
        abort(409)


def remove_account(form, days):
    if g.admin:
        abort(403)
    if form.get("confirm") != "delete":
        raise FormError("Confirm that you understand deletion is permanent.")
    current = verify_current_password(form)
    uid = g.user["id"]
    with transaction() as db:
        revoke_member_sessions(db, current)
        if days:
            deadline = db.execute("SELECT datetime('now', ?)", (f"+{days} days",)).fetchone()[0]
            db.execute("INSERT INTO account_deletions (user_id, deadline) VALUES (?, ?)", (uid, deadline))
            return deadline
        db.execute("DELETE FROM users WHERE id = ?", (uid,))


def personal_css():
    if "custom_css" not in g.permissions:
        abort(403)
    row = database().execute("SELECT css FROM user_styles WHERE user_id = ?", (g.user["id"],)).fetchone()
    return row["css"] if row else ""


def save_css(css):
    css = css.replace("\r\n", "\n").replace("\r", "\n")
    if len(css) > MAX_CSS_LENGTH:
        raise FormError(f"Use at most {MAX_CSS_LENGTH:,} characters.")
    if "\0" in css:
        raise FormError("Remove null characters from your stylesheet.")
    with transaction() as db:
        # Recheck access in case it changed while the form was uploading.
        load_account()
        if "custom_css" not in g.permissions:
            abort(403)
        uid = g.user["id"]
        if css.strip():
            db.execute("""
                INSERT INTO user_styles (user_id, css) VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET css = excluded.css
            """, (uid, css))
        else:
            db.execute("DELETE FROM user_styles WHERE user_id = ?", (uid,))

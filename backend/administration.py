"""Signup, account administration and event queries shared by all frontends."""

import secrets
import sqlite3

from flask import abort

from .accounts import PERMISSIONS, FormError, category_id, database, digest, settings, transaction
from .rules import pause_unavailable

MODES = {
    "open": ("Open signups", "Anyone can create an account and sign in immediately.", "globe"),
    "approval": ("Closed signups", "Anyone can apply. You approve each request before an account is created.", "users"),
    "invite": ("Invite only", "A single-use invite code is required to sign up.", "ticket"),
    "closed": ("Closed", "Only you can create accounts from the Users page.", "lock"),
}
OVERRIDES = {"inherit": None, "allow": 1, "deny": 0}


def save_signups(mode, category):
    if not isinstance(mode, str) or mode not in MODES:
        abort(400)
    with transaction() as db:
        db.execute("UPDATE settings SET signup = ?, default_category = ?", (mode, category_id(category)))


def active_invites():
    return database().execute("""
        SELECT id, expires FROM invites WHERE expires > CURRENT_TIMESTAMP ORDER BY id DESC
    """)


def create_invite():
    code = secrets.token_urlsafe(18)
    with transaction() as db:
        if settings()["signup"] != "invite":
            abort(403)
        db.execute("DELETE FROM invites WHERE expires <= CURRENT_TIMESTAMP")
        key = db.execute("INSERT INTO invites (digest) VALUES (?)", (digest(code),)).lastrowid
        expires = db.execute("SELECT expires FROM invites WHERE id = ?", (key,)).fetchone()[0]
    return {"id": key, "code": code, "expires": expires}


def revoke_invite(invite_id):
    with database() as db:
        if not db.execute("DELETE FROM invites WHERE id = ?", (invite_id,)).rowcount:
            abort(404)


def pending_requests():
    return database().execute("SELECT id, username, created FROM requests ORDER BY id")


def decide_request(request_id, decision):
    if decision not in ("approve", "reject"):
        abort(400)
    with transaction() as db:
        if decision == "approve":
            policy = settings()
            if policy["signup"] != "approval":
                abort(403)
            db.execute("""
                INSERT INTO users (username, password_hash, category_id)
                SELECT username, password_hash, ? FROM requests WHERE id = ?
            """, (policy["default_category"], request_id))
        if not db.execute("DELETE FROM requests WHERE id = ?", (request_id,)).rowcount:
            abort(404)


def members(user_id=None):
    return database().execute("""
        SELECT u.id, u.username, u.category_id, c.name AS category, u.watch, u.download, u.comments, u.custom_css,
               u.watch IS NOT NULL OR u.download IS NOT NULL OR u.comments IS NOT NULL
                   OR u.custom_css IS NOT NULL AS custom
        FROM users u LEFT JOIN categories c ON u.category_id = c.id
        WHERE ? IS NULL OR u.id = ? ORDER BY u.id != 1, u.username
    """, (user_id, user_id))


def member(user_id):
    row = members(user_id).fetchone()
    if not row:
        abort(404)
    return row


def update_member(user_id, category, overrides):
    if user_id == 1:
        abort(403)
    if overrides.keys() - PERMISSIONS.keys():
        abort(400)
    with transaction() as db:
        row = member(user_id)
        values = {key: row[key] for key in PERMISSIONS}
        for key, choice in overrides.items():
            if not isinstance(choice, str) or choice not in OVERRIDES:
                abort(400)
            values[key] = OVERRIDES[choice]
        values.update(category=category_id(category) if category is not None else row["category_id"], user_id=user_id)
        db.execute("""
            UPDATE users SET category_id = :category, watch = :watch, download = :download,
                comments = :comments, custom_css = :custom_css
            WHERE id = :user_id AND id != 1
        """, values)
        pause_unavailable(db)


def categories():
    return database().execute("""
        SELECT c.*, count(u.id) AS members FROM categories c
        LEFT JOIN users u ON u.category_id = c.id GROUP BY c.id ORDER BY c.name
    """)


def save_css_policy(enabled):
    with database() as db:
        db.execute("UPDATE settings SET custom_css = ? WHERE id = 1", (enabled,))


def save_category(category, name, permissions):
    name = name.strip()
    if not 1 <= len(name) <= 40 or not name.isprintable():
        raise FormError("Use 1 to 40 characters for the category name.")
    if name.casefold() == "admin":
        raise FormError("Admin is reserved for the first account.")
    values = dict(permissions, name=name, category=category)
    try:
        with transaction() as db:
            if category is None:
                return db.execute("""
                    INSERT INTO categories (name, watch, download, comments, custom_css)
                    VALUES (:name, :watch, :download, :comments, :custom_css)
                """, values).lastrowid
            if not db.execute("""
                UPDATE categories SET name = :name, watch = :watch, download = :download,
                    comments = :comments, custom_css = :custom_css WHERE id = :category
            """, values).rowcount:
                abort(404)
            pause_unavailable(db)
            return category
    except sqlite3.IntegrityError:
        raise FormError("That category name is already in use.") from None


def delete_category(category):
    try:
        with database() as db:
            if not db.execute("DELETE FROM categories WHERE id = ?", (category,)).rowcount:
                abort(404)
    except sqlite3.IntegrityError:
        raise FormError("Reassign users and change the default before deleting a category in use.") from None


def activity(selected, actor, before, limit):
    if any(value is not None and not 0 < value < 2**63 for value in (before, actor)):
        abort(400)
    marks = ",".join("?" for _ in selected)
    return database().execute(f"""
        SELECT e.id, created, kind, user_id, username, action, status, detail
        FROM events e LEFT JOIN users u ON u.id = e.user_id
        WHERE kind IN ({marks}) AND (? IS NULL OR e.user_id = ?)
              AND (? IS NULL OR e.id < ?)
        ORDER BY e.id DESC LIMIT ?
    """, (*selected, actor, actor, before, before, limit + 1)).fetchall() if selected else []

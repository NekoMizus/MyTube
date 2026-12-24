"""SQLite storage and access rules for MyTube accounts."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re
import secrets
import sqlite3

from flask import abort, current_app, g, session
from werkzeug.security import generate_password_hash

PERMISSIONS = {
    "watch": ("Watch videos", "Browse the library and play local videos."),
    "download": ("Add videos", "Search YouTube and Nico, download videos and tracks, and import or refresh channels and playlists."),
    "comments": ("View comments", "Read downloaded comments and write local replies."),
    "custom_css": ("Custom CSS", "Change the look of the library with a personal stylesheet."),
}


class FormError(ValueError):
    """A validation message safe to show to the person submitting the form."""


def database():
    if "db" not in g:
        db = sqlite3.connect(current_app.config["DATABASE"])
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        g.db = db
    return g.db


def close_database(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def transaction():
    # Serialize decisions that depend on current signup policy, names or codes.
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def init_accounts(app):
    app.teardown_appcontext(close_database)

    @app.before_request
    def reset_access():
        # A caller may serve several requests within the same application context.
        for key in ("user", "admin", "permissions", "session_digest", "native", "signed_in_id",
                    "token_id", "scopes", "media_link", "media_signer"):
            g.pop(key, None)

    Path(app.config["DATABASE"]).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with app.app_context():
        database().executescript(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
        with transaction() as db:
            # Upgrade existing installations. A NULL user override inherits the category.
            for table in ("settings", "categories", "users"):
                if not any(row["name"] == "custom_css" for row in db.execute(f"PRAGMA table_info({table})")):
                    default = "" if table == "users" else "NOT NULL DEFAULT 1"
                    db.execute(f"ALTER TABLE {table} ADD COLUMN custom_css INTEGER {default} CHECK (custom_css IN (0, 1))")
            if not db.execute("SELECT 1 FROM settings").fetchone():
                db.execute("INSERT INTO categories (id, name, watch, download, comments) VALUES (1, 'Members', 1, 0, 1)")
                db.execute("INSERT INTO settings (id, signup, default_category, secret) VALUES (1, 'closed', 1, ?)",
                           (secrets.token_bytes(32),))
            if not app.secret_key:
                app.secret_key = db.execute("SELECT secret FROM settings").fetchone()[0]


def settings():
    return database().execute("SELECT signup, default_category, custom_css FROM settings").fetchone()


def signup_mode():
    if not database().execute("SELECT 1 FROM users WHERE id = 1").fetchone():
        return "setup"
    return settings()["signup"]


def digest(token):
    return sha256(token.encode()).digest()


def check_csrf(token):
    if not token or not secrets.compare_digest(token.encode(), session.get("csrf", "").encode()):
        abort(403)


def purge_expired_accounts(db):
    db.execute("""
        DELETE FROM users WHERE id IN (
            SELECT user_id FROM account_deletions WHERE deadline <= CURRENT_TIMESTAMP
        )
    """)


def accept_attempt(address):
    # Limit expensive password operations across workers and browser sessions.
    source = digest(address)
    with transaction() as db:
        purge_expired_accounts(db)
        db.execute("DELETE FROM auth_attempts WHERE attempted <= datetime('now', '-1 minute')")
        attempts = db.execute("SELECT count(*) FROM auth_attempts WHERE source = ?", (source,)).fetchone()[0]
        if attempts >= 20:
            return False
        db.execute("INSERT INTO auth_attempts (source) VALUES (?)", (source,))
    return True


def load_account(*, token_user=None):
    g.user = None
    g.admin = False
    g.permissions = set()
    # Both credentials share the same live category and override policy.
    if token_user is None:
        if "session_digest" not in g:
            if "sid" not in session:
                return
            g.session_digest = digest(session["sid"])
        selector = "u.id = (SELECT user_id FROM sessions WHERE digest = ? AND expires > CURRENT_TIMESTAMP)"
        value = g.session_digest
    else:
        selector, value = "u.id = ?", token_user
    user = database().execute(f"""
        SELECT u.id, u.username, u.category_id, c.name AS category,
               coalesce(u.watch, c.watch) AS watch,
               coalesce(u.download, c.download) AS download,
               coalesce(u.comments, c.comments) AS comments,
               coalesce(u.custom_css, c.custom_css) AS custom_css,
               policy.custom_css AS css_enabled,
               EXISTS (SELECT 1 FROM user_styles WHERE user_id = u.id) AS has_css
        FROM users u
        LEFT JOIN categories c ON c.id = u.category_id
        JOIN settings policy ON policy.id = 1
        WHERE {selector} AND NOT EXISTS (SELECT 1 FROM account_deletions WHERE user_id = u.id)
    """, (value,)).fetchone()
    if user is None:
        if token_user is None and not g.get("native"):
            session.clear()
        return
    g.user = user
    g.admin = user["id"] == 1
    g.permissions = {key for key in PERMISSIONS if g.admin or user[key]}
    if not user["css_enabled"]:
        g.permissions.discard("custom_css")


def sign_in(user_id, verified_hash=None, deadline=None, *, native=False, device=None):
    token = ("ms_" if native else "") + secrets.token_urlsafe(32)
    with transaction() as db:
        # Never undo a deletion scheduled while the password was being verified.
        if not db.execute("""
            SELECT 1 FROM users u LEFT JOIN account_deletions d ON d.user_id = u.id
            WHERE u.id = ? AND (? IS NULL OR u.password_hash = ?)
              AND d.deadline IS ? AND (d.deadline IS NULL OR d.deadline > CURRENT_TIMESTAMP)
        """, (user_id, verified_hash, verified_hash, deadline)).fetchone():
            return False
        if deadline:
            db.execute("DELETE FROM account_deletions WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM sessions WHERE expires <= CURRENT_TIMESTAMP")
        key = digest(token)
        db.execute("INSERT INTO sessions (digest, user_id) VALUES (?, ?)", (key, user_id))
        db.execute("INSERT INTO session_devices (digest, kind, name) VALUES (?, ?, ?)",
                   (key, "app" if native else "browser", device))
    if not native:
        session.clear()
        session["sid"] = token
    g.signed_in_id = user_id
    return token


def sign_out():
    with database() as db:
        db.execute("DELETE FROM sessions WHERE digest = ?", (g.session_digest,))
    if not g.get("native"):
        session.clear()


def active_sessions():
    return database().execute("""
        SELECT d.id, d.kind, d.name, d.created, s.expires, s.digest = ? AS current
        FROM sessions s JOIN session_devices d USING (digest)
        WHERE s.user_id = ? AND s.expires > CURRENT_TIMESTAMP ORDER BY current DESC, d.id DESC
    """, (g.session_digest, g.user["id"]))


def revoke_session(device_id):
    if not 0 < device_id < 2**63:
        abort(404)
    with transaction() as db:
        row = db.execute("""
            SELECT s.digest FROM sessions s JOIN session_devices d USING (digest)
            WHERE d.id = ? AND s.user_id = ? AND s.expires > CURRENT_TIMESTAMP
        """, (device_id, g.user["id"])).fetchone()
        if not row:
            abort(404)
        if row["digest"] == g.session_digest:
            abort(409)
        db.execute("DELETE FROM sessions WHERE digest = ?", (row["digest"],))


def password_hash(form):
    password = form.get("password", "")
    if not 12 <= len(password) <= 128:
        raise FormError("Use a password with 12 to 128 characters.")
    if password != form.get("confirm"):
        raise FormError("The passwords don’t match.")
    return generate_password_hash(password)


def category_id(value):
    if not re.fullmatch(r"[1-9][0-9]{0,17}", value or ""):
        raise FormError("Choose a category.")
    if not database().execute("SELECT 1 FROM categories WHERE id = ?", (value,)).fetchone():
        raise FormError("That category no longer exists.")
    return int(value)


def create_account(form, *, by_admin=False):
    username = form.get("username", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", username):
        raise FormError("Use 1–32 letters, numbers, periods, underscores or hyphens for the username.")
    hashed = password_hash(form)
    with transaction() as db:
        purge_expired_accounts(db)
        mode = signup_mode()
        if by_admin:
            category = category_id(form.get("category"))
        else:
            if mode == "closed" or mode != form.get("mode"):
                raise FormError("Signup settings changed. Please reload the page.")
            category = None if mode == "setup" else settings()["default_category"]
            if mode == "invite":
                code = form.get("invite", "").strip()
                used = db.execute("DELETE FROM invites WHERE digest = ? AND expires > CURRENT_TIMESTAMP",
                                  (digest(code),))
                if not used.rowcount:
                    raise FormError("This invite code is invalid or has expired.")

        taken = db.execute("""
            SELECT 1 FROM users WHERE username = ? UNION ALL
            SELECT 1 FROM requests WHERE username = ?
        """, (username, username)).fetchone()
        if taken:
            raise FormError("That username is unavailable.")
        if not by_admin and mode == "approval":
            db.execute("INSERT INTO requests (username, password_hash) VALUES (?, ?)", (username, hashed))
            return None
        return db.execute("INSERT INTO users (username, password_hash, category_id) VALUES (?, ?, ?)",
                          (username, hashed, category)).lastrowid

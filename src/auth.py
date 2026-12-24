"""Sign-in, signup and access checks shared by the app and the admin panel."""

import json
import re
import secrets

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .account_export import account_data
from .accounts import (PERMISSIONS, FormError, accept_attempt, active_sessions, create_account, database, load_account,
                       password_hash, revoke_session, sign_in, sign_out, signup_mode, transaction)

auth = Blueprint("auth", __name__)
MAX_CSS_LENGTH = 32_768
MAX_RECOVERY_DAYS = 365


@auth.app_template_global()
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@auth.before_app_request
def authenticate():
    if request.endpoint in (None, "static") or request.blueprint == "api":
        return
    load_account()
    if request.method == "POST":
        if request.endpoint == "playlists.order" and g.user:
            request.max_content_length = 1_048_576
        elif request.endpoint in ("playlists.create", "playlists.edit") and g.user:
            # Up to 5,000 characters in a URL-encoded Unicode description.
            request.max_content_length = 65_536
        elif request.endpoint == "auth.appearance" and "custom_css" in g.permissions:
            # A URL-encoded Unicode character takes up to twelve bytes.
            request.max_content_length = MAX_CSS_LENGTH * 12 + 1024
        token = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
        if not token or not secrets.compare_digest(token.encode(), session.get("csrf", "").encode()):
            abort(403)
        if request.endpoint in ("auth.login", "auth.signup", "auth.account", "auth.delete_account"):
            if not accept_attempt(request.remote_addr or ""):
                return "Too many attempts. Try again in a minute.", 429, {"Retry-After": "60"}
    if request.endpoint in ("auth.login", "auth.signup"):
        if g.user:
            return redirect(url_for("home"))
        return
    if not g.user:
        if request.endpoint in ("media", "channels.thumbnail", "auth.custom_css") or request.method == "POST":
            abort(401)
        endpoint = "auth.signup" if signup_mode() == "setup" else "auth.login"
        return redirect(url_for(endpoint, next=request.full_path.rstrip("?")))
    library = request.blueprint in ("channels", "jobs", "playlists", "playback", "notifications", "search") or request.endpoint in (
        "home", "watch", "media", "download_video")
    if library and "watch" not in g.permissions:
        if request.endpoint in ("home", "watch"):
            return render_template("denied.html", message="Your account doesn’t have library access."), 403
        abort(403)


def destination():
    # Keep shared video links and searches, including timestamps, on this server.
    target = request.args.get("next", "")
    pages = ("/", "/watch", "/shorts", "/clips", "/settings", "/settings/appearance", "/settings/search", "/playlist")
    if target.isprintable() and target.partition("?")[0] in pages:
        return target
    if target.isprintable() and target.startswith(("/playlist/youtube/", "/playlist/nico/", "/shorts/")):
        return target
    return url_for("home")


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


@auth.route("/login", methods=["GET", "POST"])
def login():
    mode = signup_mode()
    if mode == "setup":
        return redirect(url_for("auth.signup", next=destination()))
    error = None
    if request.method == "POST":
        token, restored = login_session(request.form)
        if restored:
            flash("Account deletion canceled. Your account is active again.")
            return redirect(url_for("auth.account"))
        if token:
            return redirect(destination())
        error = "Incorrect username or password."
    return render_template("auth.html", mode=mode, login=True, error=error, target=destination())


@auth.route("/signup", methods=["GET", "POST"])
def signup():
    mode = signup_mode()
    error = None
    if request.method == "POST":
        if mode == "closed":
            abort(403)
        try:
            user_id = create_account(request.form)
        except FormError as exc:
            error = str(exc)
        else:
            if user_id is None:
                flash("Request sent. You can sign in once the admin approves your account.")
                return redirect(url_for("auth.login", next=destination()))
            sign_in(user_id)
            return redirect(destination())
    return render_template("auth.html", mode=mode, error=error, target=destination())


@auth.post("/logout")
def logout():
    sign_out()
    return redirect(url_for("auth.login"))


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


@auth.route("/settings", methods=["GET", "POST"])
def account():
    error = None
    if request.method == "POST":
        try:
            change_password(request.form)
        except FormError as exc:
            error = str(exc)
        else:
            flash("Password changed. Other sessions have been signed out.")
            return redirect(url_for("auth.account"))
    return render_template("account.html", permissions=PERMISSIONS, devices=active_sessions().fetchall(), error=error)


@auth.post("/settings/sessions/<int:device_id>/revoke")
def revoke_device(device_id):
    revoke_session(device_id)
    flash("Device signed out.")
    return redirect(url_for("auth.account"))


@auth.post("/settings/export")
def export_account():
    # Read a single snapshot, including the session and current permissions.
    with database() as db:
        db.execute("BEGIN")
        load_account()
        if not g.user:
            abort(401)
        data = account_data(db)
    response = Response(json.dumps(data, ensure_ascii=False, indent=2), mimetype="application/json")
    response.headers.set("Content-Disposition", "attachment", filename="mytube-account.json")
    return response


def recovery_days(form):
    if form.getlist("timing") == ["now"]:
        return 0
    values = form.getlist("days")
    if (form.getlist("timing") != ["later"] or len(values) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,2}", values[0]) or int(values[0]) > MAX_RECOVERY_DAYS):
        raise FormError(f"Choose immediate deletion or enter 1 to {MAX_RECOVERY_DAYS} whole days.")
    return int(values[0])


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


@auth.route("/settings/delete", methods=["GET", "POST"])
def delete_account():
    if g.admin:
        abort(403)
    error = None
    if request.method == "POST":
        try:
            days = recovery_days(request.form)
            deadline = remove_account(request.form, days)
        except FormError as exc:
            error = str(exc)
        else:
            session.clear()
            if days:
                flash(f"Deletion scheduled. Sign in before {deadline} UTC to keep your account.")
            else:
                flash("Your account has been permanently deleted.")
            return redirect(url_for("auth.login"))
    return render_template("delete-account.html", error=error, max_days=MAX_RECOVERY_DAYS)


def personal_css():
    if "custom_css" not in g.permissions:
        abort(403)
    row = database().execute("SELECT css FROM user_styles WHERE user_id = ?", (g.user["id"],)).fetchone()
    return row["css"] if row else ""


@auth.get("/settings/custom.css")
def custom_css():
    # Keep user content out of the HTML parser, even for closing style tags.
    response = Response(personal_css(), mimetype="text/css")
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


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


@auth.route("/settings/appearance", methods=["GET", "POST"])
def appearance():
    css = personal_css()
    error = None
    if request.method == "POST":
        css = request.form["css"]
        try:
            save_css(css)
        except FormError as exc:
            error = str(exc)
        else:
            flash("Custom CSS saved." if css.strip() else "Default appearance restored.")
            return redirect(url_for("auth.appearance"))
    return render_template("appearance.html", css=css, limit=MAX_CSS_LENGTH, error=error)

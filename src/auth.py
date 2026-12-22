"""Sign-in, signup and access checks shared by the app and the admin panel."""

import secrets

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .accounts import (PERMISSIONS, FormError, accept_attempt, create_account, database, load_account,
                       password_hash, sign_in, sign_out, signup_mode, transaction)

auth = Blueprint("auth", __name__)
MAX_CSS_LENGTH = 32_768


@auth.app_template_global()
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@auth.before_app_request
def authenticate():
    if request.endpoint in (None, "static"):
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
        if request.endpoint in ("auth.login", "auth.signup", "auth.account"):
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
    library = request.blueprint in ("channels", "jobs", "playlists", "notifications", "search") or request.endpoint in (
        "home", "watch", "media", "download_video")
    if library and "watch" not in g.permissions:
        if request.endpoint in ("home", "watch"):
            return render_template("denied.html", message="Your account doesn’t have library access."), 403
        abort(403)


def destination():
    # Keep shared video links and searches, including timestamps, on this server.
    target = request.args.get("next", "")
    pages = ("/", "/watch", "/settings", "/settings/appearance", "/settings/search", "/playlist")
    if target.isprintable() and target.partition("?")[0] in pages:
        return target
    if target.isprintable() and target.startswith(("/playlist/youtube/", "/playlist/nico/")):
        return target
    return url_for("home")


@auth.route("/login", methods=["GET", "POST"])
def login():
    mode = signup_mode()
    if mode == "setup":
        return redirect(url_for("auth.signup", next=destination()))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = database().execute("SELECT id, password_hash FROM users WHERE username = ?",
                                  (username,)).fetchone()
        if not user:
            # Unknown names should still incur the cost of hashing a password.
            generate_password_hash(password)
        elif check_password_hash(user["password_hash"], password):
            if sign_in(user["id"], user["password_hash"]):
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


@auth.route("/settings", methods=["GET", "POST"])
def account():
    error = None
    if request.method == "POST":
        if g.admin:
            abort(403)
        uid = g.user["id"]
        current = database().execute("SELECT password_hash FROM users WHERE id = ?", (uid,)).fetchone()[0]
        try:
            if not check_password_hash(current, request.form.get("current", "")):
                raise FormError("Incorrect current password.")
            hashed = password_hash(request.form)
            with transaction() as db:
                changed = db.execute("""
                    UPDATE users SET password_hash = ? WHERE id = ? AND id != 1 AND password_hash = ?
                """, (hashed, uid, current))
                if not changed.rowcount:
                    abort(409)
                db.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
        except FormError as exc:
            error = str(exc)
        else:
            if not sign_in(uid, hashed):
                abort(409)
            flash("Password changed. Other sessions have been signed out.")
            return redirect(url_for("auth.account"))
    return render_template("account.html", permissions=PERMISSIONS, error=error)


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


@auth.route("/settings/appearance", methods=["GET", "POST"])
def appearance():
    css = personal_css()
    error = None
    if request.method == "POST":
        css = request.form["css"].replace("\r\n", "\n").replace("\r", "\n")
        if len(css) > MAX_CSS_LENGTH:
            error = f"Use at most {MAX_CSS_LENGTH:,} characters."
        elif "\0" in css:
            error = "Remove null characters from your stylesheet."
        else:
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
            flash("Custom CSS saved." if css.strip() else "Default appearance restored.")
            return redirect(url_for("auth.appearance"))
    return render_template("appearance.html", css=css, limit=MAX_CSS_LENGTH, error=error)

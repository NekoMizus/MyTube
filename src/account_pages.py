"""Website authentication, account settings and non-JavaScript form submissions."""

import re
import secrets

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for

from .account_export import export_account
from .accounts import (PERMISSIONS, FormError, accept_attempt, active_sessions, check_csrf, create_account,
                       load_account, revoke_session, sign_in, sign_out, signup_mode)
from .api.access import SCOPES, allowed_origins, app_tokens, available_scopes, issue_token, revoke_token, save_origins
from .auth import (MAX_CSS_LENGTH, MAX_RECOVERY_DAYS, change_password, login_session,
                   personal_css, remove_account, save_css)

auth = Blueprint("auth", __name__)
api_settings = Blueprint("api_settings", __name__)
auth.post("/settings/export")(export_account)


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
        check_csrf(token)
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


def recovery_days(form):
    if form.getlist("timing") == ["now"]:
        return 0
    values = form.getlist("days")
    if (form.getlist("timing") != ["later"] or len(values) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,2}", values[0]) or int(values[0]) > MAX_RECOVERY_DAYS):
        raise FormError(f"Choose immediate deletion or enter 1 to {MAX_RECOVERY_DAYS} whole days.")
    return int(values[0])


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
        css = request.form["css"]
        try:
            save_css(css)
        except FormError as exc:
            error = str(exc)
        else:
            flash("Custom CSS saved." if css.strip() else "Default appearance restored.")
            return redirect(url_for("auth.appearance"))
    return render_template("appearance.html", css=css, limit=MAX_CSS_LENGTH, error=error)


@api_settings.route("/settings/api", methods=["GET", "POST"])
def access():
    secret = error = None
    if request.method == "POST":
        try:
            _, secret = issue_token(request.form.get("name", ""), request.form.get("days", ""),
                                    request.form.getlist("scope"))
        except FormError as exc:
            error = str(exc)
    tokens = app_tokens().fetchall()
    origins = allowed_origins() if g.admin else []
    return render_template("api-access.html", secret=secret, error=error, tokens=tokens,
                           scopes=SCOPES, available=available_scopes(), origins=origins)


@api_settings.post("/settings/api/<int:token_id>/revoke")
def revoke(token_id):
    revoke_token(token_id)
    flash("App access revoked.")
    return redirect(url_for(".access"))


@api_settings.post("/settings/api/origins")
def origins():
    if not g.admin:
        abort(403)
    sites = {v.strip() for v in request.form.get("origins", "").splitlines() if v.strip()}
    try:
        save_origins(sites)
    except FormError as exc:
        flash(str(exc), "error")
    else:
        flash("Allowed origins saved.")
    return redirect(url_for(".access"))

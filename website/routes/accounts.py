"""Browser authentication, account settings and non-JavaScript forms."""

import re

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for

from ..client import FormError, call, collection, send
from ..gateway import check_csrf, start_session

auth = Blueprint("auth", __name__)
api_settings = Blueprint("api_settings", __name__)


@auth.before_app_request
def authenticate():
    g.user, g.admin, g.permissions = None, False, set()
    g.pop("navigation", None)
    if request.endpoint in (None, "static") or request.blueprint == "gateway":
        return
    if request.method == "POST":
        if request.endpoint == "playlists.order":
            request.max_content_length = 1_048_576
        elif request.endpoint in ("playlists.create", "playlists.edit"):
            request.max_content_length = 65_536
        elif request.endpoint == "auth.appearance":
            request.max_content_length = 32_768 * 12 + 1024
    if "sid" in session:
        g.user = call("/me", allow=(401,))
        if g.user:
            g.permissions = set(g.user["permissions"])
            g.admin = g.user["admin"]
    if request.method == "POST":
        # An expired session also invalidates forms issued before it ended.
        check_csrf(request.headers.get("X-CSRF-Token") or request.form.get("csrf", ""))
    if request.endpoint in ("auth.login", "auth.signup"):
        if g.user:
            return redirect(url_for("home"))
        return
    if not g.user:
        if request.endpoint == "auth.custom_css" or request.method == "POST":
            abort(401)
        endpoint = "auth.signup" if signup_mode() == "setup" else "auth.login"
        return redirect(url_for(endpoint, next=request.full_path.rstrip("?")))
    if request.blueprint not in ("auth", "api_settings", "admin", "recommendations") and "watch" not in g.permissions:
        if request.endpoint in ("home", "watch"):
            return render_template("denied.html", message="Your account doesn’t have library access."), 403
        abort(403)


def signup_mode():
    return call("/info")["signup"]


def destination():
    # Keep shared video links and searches, including timestamps, on this server.
    target = request.args.get("next", "")
    pages = ("/", "/watch", "/shorts", "/clips", "/settings", "/settings/appearance", "/settings/search", "/playlist")
    if target.isprintable() and target.partition("?")[0] in pages:
        return target
    if target.isprintable() and target.startswith(("/playlist/youtube/", "/playlist/nico/", "/shorts/")):
        return target
    return url_for("home")


def credentials(*extra):
    return {key: request.form.get(key, "") for key in ("username", "password", *extra)}


@auth.route("/login", methods=["GET", "POST"])
def login():
    mode = signup_mode()
    if mode == "setup":
        return redirect(url_for("auth.signup", next=destination()))
    error = None
    if request.method == "POST":
        data = credentials() | {"device": "MyTube website"}
        result = call("/auth/login", method="POST", data=data, allow=(401,))
        if result:
            start_session(result)
            if result["restored"]:
                flash("Account deletion canceled. Your account is active again.")
                return redirect(url_for("auth.account"))
            return redirect(destination())
        error = "Incorrect username or password."
    return render_template("auth.html", mode=mode, login=True, error=error, target=destination())


@auth.route("/signup", methods=["GET", "POST"])
def signup():
    mode = signup_mode()
    error = None
    if request.method == "POST":
        data = credentials("confirm", "mode", "invite") | {"device": "MyTube website"}
        try:
            result = call("/auth/signup", method="POST", data=data)
        except FormError as exc:
            error = str(exc)
        else:
            if result.get("pending"):
                flash("Request sent. You can sign in once the admin approves your account.")
                return redirect(url_for("auth.login", next=destination()))
            start_session(result)
            return redirect(destination())
    return render_template("auth.html", mode=mode, error=error, target=destination())


@auth.post("/logout")
def logout():
    call("/auth/logout", method="POST")
    session.clear()
    return redirect(url_for("auth.login"))


@auth.post("/settings/export")
def export_account():
    return send("GET", "/me/export", stream=True)


@auth.route("/settings", methods=["GET", "POST"])
def account():
    error = None
    if request.method == "POST":
        data = {key: request.form.get(key, "") for key in ("current", "password", "confirm")}
        try:
            call("/me/password", method="PUT", data=data)
        except FormError as exc:
            error = str(exc)
        else:
            session.clear()
            flash("Password changed. Sign in again with your new password.")
            return redirect(url_for("auth.login"))
    permissions = {key: (info["label"], info["description"]) for key, info in g.user["permission_info"].items()}
    return render_template("account.html", permissions=permissions, devices=collection("/me/sessions")["items"], error=error)


@auth.post("/settings/sessions/<int:device_id>/revoke")
def revoke_device(device_id):
    call(f"/me/sessions/{device_id}", method="DELETE")
    flash("Device signed out.")
    return redirect(url_for("auth.account"))


def recovery_days(form):
    if form.getlist("timing") == ["now"]:
        return 0
    values = form.getlist("days")
    limit = g.user["max_recovery_days"]
    if (form.getlist("timing") != ["later"] or len(values) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,2}", values[0]) or int(values[0]) > limit):
        raise FormError(f"Choose immediate deletion or enter 1 to {limit} whole days.")
    return int(values[0])


@auth.route("/settings/delete", methods=["GET", "POST"])
def delete_account():
    if g.admin:
        abort(403)
    error = None
    if request.method == "POST":
        try:
            data = {"current": request.form.get("current", ""), "days": recovery_days(request.form),
                    "confirm": request.form.get("confirm", "")}
            deadline = call("/me", method="DELETE", data=data)["deadline"]
        except FormError as exc:
            error = str(exc)
        else:
            session.clear()
            if deadline:
                flash(f"Deletion scheduled. Sign in before {deadline} UTC to keep your account.")
            else:
                flash("Your account has been permanently deleted.")
            return redirect(url_for("auth.login"))
    return render_template("delete-account.html", error=error, max_days=g.user["max_recovery_days"])


@auth.get("/settings/custom.css")
def custom_css():
    response = Response(call("/me/appearance")["css"], mimetype="text/css")
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@auth.route("/settings/appearance", methods=["GET", "POST"])
def appearance():
    style = call("/me/appearance")
    css = style["css"]
    error = None
    if request.method == "POST":
        css = request.form["css"]
        try:
            call("/me/appearance", method="PUT", data={"css": css})
        except FormError as exc:
            error = str(exc)
        else:
            flash("Custom CSS saved." if css.strip() else "Default appearance restored.")
            return redirect(url_for("auth.appearance"))
    return render_template("appearance.html", css=css, limit=style["limit"], error=error)


@api_settings.route("/settings/api", methods=["GET", "POST"])
def access():
    secret = error = None
    if request.method == "POST":
        data = {"name": request.form.get("name", ""), "scopes": request.form.getlist("scope")}
        try:
            if days := request.form.get("days"):
                if not re.fullmatch("[0-9]{1,4}", days):
                    raise FormError("Choose a lifetime of 1 to 3650 days, or leave it blank.")
                data["days"] = int(days)
            secret = call("/me/tokens", method="POST", data=data)["token"]
        except FormError as exc:
            error = str(exc)
    tokens = collection("/me/tokens")
    for token in tokens["items"]:
        token["scopes"] = " ".join(token["scopes"])
    origins = call("/admin/origins")["origins"] if g.admin else []
    return render_template("api-access.html", secret=secret, error=error, tokens=tokens["items"],
                           scopes=tokens["labels"], available=tokens["available"], origins=origins)


@api_settings.post("/settings/api/<int:token_id>/revoke")
def revoke(token_id):
    call(f"/me/tokens/{token_id}", method="DELETE")
    flash("App access revoked.")
    return redirect(url_for(".access"))


@api_settings.post("/settings/api/origins")
def origins():
    sites = [v.strip() for v in request.form.get("origins", "").splitlines() if v.strip()]
    try:
        call("/admin/origins", method="PUT", data={"origins": sites})
    except FormError as exc:
        flash(str(exc), "error")
    else:
        flash("Allowed origins saved.")
    return redirect(url_for(".access"))

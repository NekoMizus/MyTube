"""First-party clients use revocable account sessions. App tokens stay scoped."""

from flask import abort, g, request, session

from ..account_export import export_account
from ..accounts import (FormError, accept_attempt, active_sessions, create_account, database, digest,
                        revoke_session, sign_in, sign_out, signup_mode)
from ..auth import (MAX_CSS_LENGTH, MAX_RECOVERY_DAYS, change_password, login_session,
                    personal_css, remove_account, save_css)
from ..recommendations import feed_context
from ..search import LAYOUTS, SOURCES, search_layout, set_search_layout
from .access import SCOPES, allowed_origins, app_tokens, available_scopes, issue_token, revoke_token, save_origins
from .common import account, admin_only, api, body, page, require, strings, website_session


def limit_attempts():
    if not accept_attempt(request.remote_addr or ""):
        abort(429, retry_after=60)


def device_name(data, native):
    if "device" not in data:
        return None
    name = data.pop("device").strip()
    if not native or not name.isprintable() or not 1 <= len(name) <= 80:
        raise FormError("Use a device name with 1 to 80 printable characters.")
    return name


def credentials(token, restored=False, *, native):
    if not token:
        abort(401)
    row = database().execute("SELECT expires FROM sessions WHERE digest = ?", (digest(token),)).fetchone()
    if not row:
        abort(401)
    result = {"expires": row["expires"], "restored": restored}
    if native:
        result["token"] = token
    return result


@api.post("/v1/auth/login")
def login():
    native = not website_session()
    data = strings("username", "password", "device", required=("username", "password"))
    device = device_name(data, native)
    limit_attempts()
    return credentials(*login_session(data, native=native, device=device), native=native)


@api.post("/v1/auth/signup")
def signup():
    native = not website_session()
    data = strings("username", "password", "confirm", "mode", "invite", "device",
                   required=("username", "password", "confirm", "mode"))
    device = device_name(data, native)
    limit_attempts()
    if signup_mode() == "closed":
        abort(403)
    uid = create_account(data)
    if uid is None:
        return {"pending": True}, 202
    return credentials(sign_in(uid, native=native, device=device), native=native), 201


@api.post("/v1/auth/logout")
@account
def logout():
    sign_out()
    return "", 204


@api.get("/v1/me/sessions")
@account
def sessions():
    return page(active_sessions(), lambda row: {**row, "current": bool(row["current"])})


@api.delete("/v1/me/sessions/<int:device_id>")
@account
def end_session(device_id):
    revoke_session(device_id)
    return "", 204


@api.put("/v1/me/password")
@account
def password():
    data = strings("current", "password", "confirm")
    limit_attempts()
    change_password(data)
    return "", 204


@api.delete("/v1/me")
@account
def delete_account():
    fields = ("current", "confirm", "days")
    data = body(*fields, required=fields)
    days = data["days"]
    if type(days) is not int or not 0 <= days <= MAX_RECOVERY_DAYS or not isinstance(data["current"], str):
        abort(400)
    limit_attempts()
    deadline = remove_account(data, days)
    if not g.get("native"):
        session.clear()
    return {"deadline": deadline}


@api.get("/v1/me/export")
@account
def export():
    return export_account()


@api.get("/v1/me/appearance")
@account
def appearance():
    return {"css": personal_css(), "limit": MAX_CSS_LENGTH}


@api.put("/v1/me/appearance")
@account
def update_appearance():
    if "custom_css" not in g.permissions:
        abort(403)
    request.max_content_length = MAX_CSS_LENGTH * 12 + 1024
    save_css(strings("css")["css"])
    return "", 204


@api.get("/v1/me/search")
def layout():
    require("session")
    return {"layout": search_layout(), "sources": SOURCES,
            "layouts": {key: {"label": label, "description": desc} for key, (label, desc) in LAYOUTS.items()},
            "settings": feed_context("home")["recommendation_settings"]}


@api.put("/v1/me/search")
def update_layout():
    require("session")
    set_search_layout(strings("layout")["layout"])
    return "", 204


def token_data(row):
    return {**row, "scopes": row["scopes"].split(), "expired": bool(row["expired"])}


@api.get("/v1/me/tokens")
@account
def tokens():
    return {"available": sorted(available_scopes()), "labels": {key: pair[0] for key, pair in SCOPES.items()},
            **page(app_tokens(), token_data)}


@api.post("/v1/me/tokens")
@account
def create_token():
    data = body("name", "days", "scopes", required=("name",))
    scopes = data.get("scopes", [])
    if (not isinstance(data["name"], str) or not isinstance(scopes, list)
            or not all(isinstance(v, str) for v in scopes)
            or ("days" in data and type(data["days"]) is not int)):
        abort(400)
    details, secret = issue_token(data["name"], str(data.get("days", "")), scopes)
    return {**token_data(details), "token": secret}, 201


@api.delete("/v1/me/tokens/<int:token_id>")
@account
def delete_token(token_id):
    revoke_token(token_id)
    return "", 204


@api.get("/v1/admin/origins")
@admin_only
def origins():
    return {"origins": allowed_origins()}


@api.put("/v1/admin/origins")
@admin_only
def update_origins():
    sites = body("origins", required=("origins",))["origins"]
    if not isinstance(sites, list) or not all(isinstance(v, str) for v in sites):
        abort(400)
    save_origins(sites)
    return "", 204

"""Manage named app credentials in the session-authenticated website."""

import re
import secrets
from urllib.parse import urlsplit

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..accounts import FormError, database, digest, load_account, transaction

settings = Blueprint("api_settings", __name__)
SCOPES = {
    "library:read": ("Browse the library and play media", "watch"),
    "comments:read": ("Read comments and chat replay", "comments"),
    "playlists:write": ("Manage playlists and ordering", "watch"),
    "search:remote": ("Search YouTube and Nico", "download"),
    "downloads:write": ("Queue downloads and monitor jobs", "download"),
}


def available_scopes():
    if "watch" not in g.permissions:
        return set()
    return {name for name, (_, permission) in SCOPES.items() if permission in g.permissions}


def issue_token(name, days, scopes):
    name = name.strip()
    scopes = {"library:read", *scopes}
    if not name.isprintable() or not 1 <= len(name) <= 80:
        raise FormError("Enter an app name up to 80 characters.")
    if days and (not re.fullmatch("[0-9]{1,4}", days) or not 1 <= int(days) <= 3650):
        raise FormError("Choose a lifetime of 1 to 3,650 days or leave it blank.")
    with transaction() as db:
        # Prevent a concurrent password change from leaving a new token behind.
        load_account()
        if not scopes <= available_scopes():
            abort(403)
        secret = "mt_" + secrets.token_urlsafe(32)
        key = db.execute("""
            INSERT INTO api_tokens(user_id, name, digest, scopes, expires)
            VALUES (?, ?, ?, ?, datetime('now', ?))
        """, (g.user["id"], name, digest(secret), " ".join(sorted(scopes)),
              f"+{days} days" if days else None)).lastrowid
        details = app_tokens(key).fetchone()
    return details, secret


def app_tokens(key=None):
    return database().execute("""
        SELECT id, name, scopes, created, expires, expires <= CURRENT_TIMESTAMP AS expired
        FROM api_tokens WHERE user_id = ? AND (? IS NULL OR id = ?) ORDER BY id DESC
    """, (g.user["id"], key, key))


@settings.route("/settings/api", methods=["GET", "POST"])
def access():
    secret = error = None
    if request.method == "POST":
        try:
            _, secret = issue_token(request.form.get("name", ""), request.form.get("days", ""),
                                    request.form.getlist("scope"))
        except FormError as exc:
            error = str(exc)
    tokens = app_tokens().fetchall()
    origins = [row[0] for row in database().execute("SELECT origin FROM api_origins ORDER BY origin")] if g.admin else []
    return render_template("api-access.html", secret=secret, error=error, tokens=tokens,
                           scopes=SCOPES, available=available_scopes(), origins=origins)


@settings.post("/settings/api/<int:token_id>/revoke")
def revoke(token_id):
    revoke_token(token_id)
    flash("App access revoked.")
    return redirect(url_for(".access"))


def revoke_token(token_id):
    with transaction() as db:
        if token_id >= 2**63 or not db.execute("DELETE FROM api_tokens WHERE id = ? AND user_id = ?",
                                               (token_id, g.user["id"])).rowcount:
            abort(404)


def valid_origin(value):
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        return False
    if not url.hostname or not re.fullmatch(r"[a-z0-9.-]+|[0-9a-f:]+", url.hostname):
        return False
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")):
        return False
    host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
    default = 443 if url.scheme == "https" else 80
    return value == f"{url.scheme}://{host}" + (f":{port}" if port and port != default else "")


@settings.post("/settings/api/origins")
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


def save_origins(sites):
    if not all(valid_origin(v) for v in sites):
        raise FormError("Use one exact HTTPS origin per line without a path or trailing slash. Localhost can use HTTP.")
    with transaction() as db:
        db.execute("DELETE FROM api_origins")
        db.executemany("INSERT INTO api_origins VALUES (?)", ((v,) for v in set(sites)))

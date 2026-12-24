"""Shared HTTP contract for the versioned API."""

import math
import re
from http import HTTPStatus
from itertools import islice

from flask import Blueprint, abort, current_app, g, request, url_for
from itsdangerous import BadData, URLSafeTimedSerializer

from ..accounts import FormError, check_csrf, database, digest, load_account
from ..links import website_asset
from .access import available_scopes

api = Blueprint("api", __name__, url_prefix="/api")
MEDIA_LIFETIME = 3600


def require(scope):
    if scope not in g.scopes:
        abort(403)


def media_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="mytube-media-v1")


def media_link(video_id, asset):
    if "media_signer" not in g:
        g.media_signer = media_signer()
        # Only look up the public device ID once, and only on responses with media.
        if "session" in g.scopes:
            device = database().execute("SELECT id FROM session_devices WHERE digest = ?",
                                        (g.session_digest,)).fetchone()
            if not device:
                abort(401)
            g.token_id = f"device:{device[0]}"
    ticket = g.media_signer.dumps([g.token_id, video_id, asset])
    return url_for("api.media", video_id=video_id, asset=asset, ticket=ticket)


def account(view):
    """A full account session, including members who can't browse the library."""
    view.account_only = True
    return view


def admin_only(view):
    view.admin_only = True
    return account(view)


def app_token(selector, key):
    token = database().execute(f"""
        SELECT id, user_id, scopes FROM api_tokens WHERE {selector} = ?
        AND (expires IS NULL OR expires > CURRENT_TIMESTAMP)
    """, (key,)).fetchone()
    if not token:
        abort(401)
    load_account(token_user=token["user_id"])
    if not g.user:
        abort(401)
    g.token_id = token["id"]
    g.scopes = available_scopes().intersection(token["scopes"].split())


def session_access(key=None):
    if key is not None:
        g.native = True
        g.session_digest = key
    load_account()
    if not g.user:
        abort(401)
    g.scopes = available_scopes() | {"session"}


def media_access():
    try:
        key, video, asset = media_signer().loads(request.args["ticket"], max_age=MEDIA_LIFETIME)
    except (BadData, ValueError):
        abort(401)
    if video != request.view_args["video_id"] or asset != request.view_args["asset"]:
        abort(401)
    if isinstance(key, int):
        app_token("id", key)
    elif key.startswith("device:"):
        device = database().execute("SELECT digest FROM session_devices WHERE id = ?",
                                    (key.removeprefix("device:"),)).fetchone()
        if not device:
            abort(401)
        session_access(device[0])
    else:
        # Honor unexpired one-hour links from before devices had public IDs.
        session_access(bytes.fromhex(key))


def website_session():
    """The built-in website opts into HttpOnly cookies with its own CSRF token."""
    token = request.headers.get("X-CSRF-Token")
    if token is None:
        return False
    if current_app.config["API_ONLY"] or "Authorization" in request.headers:
        abort(403)
    check_csrf(token)
    return True


@api.before_request
def authenticate():
    if request.method == "OPTIONS" or request.endpoint in (
            "api.docs", "api.specification", "api.info", "api.login", "api.signup"):
        return
    auth = request.headers.get("Authorization")
    if auth is not None:
        match = re.fullmatch(r"Bearer ((mt_|ms_)[A-Za-z0-9_-]{43})", auth, re.I)
        if not match:
            abort(401)
        if match[2] == "ms_":
            session_access(digest(match[1]))
        else:
            app_token("digest", digest(match[1]))
    elif request.endpoint == "api.media" and request.args.get("ticket"):
        media_access()
    elif not current_app.config["API_ONLY"] and website_session():
        session_access()
    else:
        abort(401)
    view = current_app.view_functions[request.endpoint]
    if getattr(view, "account_only", False):
        require("session")
        if getattr(view, "admin_only", False) and not g.admin:
            abort(403)
    elif request.endpoint != "api.me" or "session" not in g.scopes:
        require("library:read")
    if any(type(value) is int and value >= 2**63 for value in request.view_args.values()):
        abort(404)
    # The website uses its session cookie for subsequent ranges, even hours into a video.
    # External clients need signed links that work without a cookie or a bearer header.
    if auth is not None:
        g.media_link = website_asset if (request.headers.get("Prefer") == "media=website"
                                         and "session" in g.scopes) else media_link


def cors(response):
    if not request.path.startswith("/api/v1/"):
        return response
    response.vary.add("Origin")
    origin = request.headers.get("Origin")
    if origin and database().execute("SELECT 1 FROM api_origins WHERE origin = ?", (origin,)).fetchone():
        response.headers.update({
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, HEAD, POST, PATCH, PUT, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type, Range, If-Range, If-None-Match",
            "Access-Control-Expose-Headers": "Location, Retry-After, Content-Range, Accept-Ranges, ETag",
        })
    return response


def error(status, message, code=None):
    code = code or HTTPStatus(status).name.lower()
    return {"error": {"code": code, "message": message}}, status


@api.errorhandler(FormError)
def invalid(exc):
    return error(400, str(exc))


def http_error(exc):
    if not current_app.config["API_ONLY"] and not request.path.startswith("/api/"):
        return exc
    response = exc.get_response()
    if exc.code == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    response.set_data(current_app.json.dumps(error(exc.code, exc.name)[0]))
    response.mimetype = "application/json"
    return response


def check_json(value, depth=0):
    # SQLite cannot encode unpaired UTF-16 surrogates. Check nested maps and arrays too.
    if depth > 12 or isinstance(value, str) and re.search(r"[\ud800-\udfff]", value):
        abort(400)
    if isinstance(value, float) and not math.isfinite(value):
        abort(400)
    if isinstance(value, dict):
        for key, item in value.items():
            check_json(key, depth + 1)
            check_json(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            check_json(item, depth + 1)


def body(*fields, required=()):
    try:
        value = request.get_json()
    except RecursionError:
        abort(400)
    if not isinstance(value, dict) or value.keys() - set(fields) or not set(required) <= value.keys():
        abort(400)
    check_json(value)
    # Adapters may remove or rename fields. Leave Flask's cached request intact.
    return value.copy()


def strings(*fields, required=None):
    data = body(*fields, required=fields if required is None else required)
    if not all(isinstance(value, str) for value in data.values()):
        abort(400)
    return data


def number(name, default, maximum, minimum=0):
    value = request.args.get(name, str(default))
    if not re.fullmatch("[0-9]{1,19}", value) or not minimum <= int(value) <= maximum:
        abort(400)
    return int(value)


def bounds():
    return number("limit", 24, 100, 1), number("offset", 0, 10_000_000)


def page(items, transform=dict, *, sliced=False):
    limit, offset = bounds()
    rows = list(islice(items, 0 if sliced else offset, (0 if sliced else offset) + limit + 1))
    return {"items": [transform(row) for row in rows[:limit]],
            "pagination": {"limit": limit, "offset": offset, "more": len(rows) > limit}}

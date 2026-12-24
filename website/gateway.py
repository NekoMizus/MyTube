"""Same-origin JavaScript API and authenticated media streaming."""

import secrets

from flask import Blueprint, abort, jsonify, render_template, request, session

from .client import RANGE_HEADERS, Unavailable, read_json, segment, send

gateway = Blueprint("gateway", __name__)
SIGN_IN = ("/auth/login", "/auth/signup")


@gateway.app_template_global()
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf(token):
    if not token or not secrets.compare_digest(token.encode(), session.get("csrf", "").encode()):
        abort(403)


def start_session(result):
    token = result.pop("token", None)
    if not isinstance(token, str) or not token.startswith("ms_"):
        raise Unavailable
    session.clear()
    session["sid"] = token


@gateway.get("/api/docs")
def docs():
    return render_template("api-docs.html")


@gateway.route("/api/v1/<path:resource>", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def forward(resource):
    request.max_content_length = 1_048_576  # The API enforces each operation’s smaller limit.
    path = "/" + "/".join(segment(part) for part in resource.split("/"))
    method = request.method
    csrf = request.headers.get("X-CSRF-Token")
    explicit = "Authorization" in request.headers
    browser = csrf is not None and not explicit and method != "OPTIONS"
    if browser:
        check_csrf(csrf)
    elif csrf is not None and path in SIGN_IN:
        abort(403)
    allowed = ("Authorization", "Content-Type", "Prefer", *RANGE_HEADERS)
    if not browser:
        allowed += ("Origin", "Access-Control-Request-Method", "Access-Control-Request-Headers")
    headers = {key: request.headers[key] for key in allowed if key in request.headers}
    stream = path.startswith("/media/") or path == "/me/export"
    response = send(method, path, query=request.query_string.decode("latin1"), headers=headers,
                    body=request.get_data(), stream=stream, browser=browser)
    if browser and response.status_code < 300:
        if path in SIGN_IN and response.status_code != 202:
            data = read_json(response)
            start_session(data)
            return jsonify(data), response.status_code
        if (method, path) in (("POST", "/auth/logout"), ("PUT", "/me/password"), ("DELETE", "/me")):
            session.clear()
    return response


def asset(key, filename):
    if "sid" not in session:
        abort(401)
    headers = {k: request.headers[k] for k in RANGE_HEADERS if k in request.headers}
    return send(request.method, f"/media/{segment(key)}/{segment(filename)}", stream=True, headers=headers)


@gateway.get("/media/<video_id>/<filename>")
def media(video_id, filename):
    return asset(video_id, filename)


@gateway.get("/thumbnails/<key>")
def thumbnail(key):
    return asset(key, "artwork")

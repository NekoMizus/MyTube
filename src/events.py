"""Operational events. Never record request bodies, query strings or exception messages."""

import sqlite3

from flask import current_app, g, request

from .accounts import database

KINDS = {
    "system": "System", "access": "Access", "account": "Accounts", "admin": "Administration",
    "library": "Library", "download": "Downloads", "error": "Errors",
}


def record(kind, action, *, user_id=None, status=None, detail=None):
    """Record a fixed action and optional non-sensitive diagnostic outside a write transaction."""
    try:
        db = database()
        if db.in_transaction:
            # An error handler must never commit another operation's pending writes.
            return
        with db:
            db.execute("""
                INSERT INTO events (kind, user_id, action, status, detail)
                VALUES (?, (SELECT id FROM users WHERE id = ?), ?, ?, ?)
            """, (kind, user_id, action, status, detail))
    except sqlite3.Error:
        current_app.logger.warning("Unable to save operational event")


def log_request(response):
    endpoint = request.endpoint
    status = response.status_code
    if endpoint in ("static", "api.job_availability", "api.notification_count", "api.signals",
                    "recommendations.signals", "notifications.notification_summary", "jobs.availability"):
        return response
    if status >= 500:
        kind = "error"
    elif status >= 400:
        kind = "access"
    elif endpoint in ("api.media", "api.logs", "api.sponsors", "api.job", "api.chat", "media", "chat_replay",
                      "sponsors", "channels.thumbnail", "admin.logs", "jobs.status", "auth.custom_css"):
        return response
    elif request.blueprint == "admin" or request.path.startswith("/api/v1/admin/"):
        kind = "admin"
    elif request.blueprint == "auth" or request.path.startswith(("/api/v1/auth/", "/api/v1/me/")) or endpoint == "api.delete_account":
        kind = "account"
    elif endpoint in ("download_video", "channels.update", "playlists.refresh", "update_asset"):
        kind = "download"
    else:
        kind = "library"
    user = g.get("user")
    uid = g.get("signed_in_id") or (user["id"] if user else None)
    detail = None
    if endpoint == "auth.login" and request.method == "POST" and status == 200:
        detail = "Sign-in failed"
    elif kind == "admin" and request.view_args:
        detail = ", ".join(f"{key} {value}" for key, value in request.view_args.items()
                           if type(value) is int)
    record(kind, f"{request.method} {endpoint or 'unknown route'}", user_id=uid, status=status, detail=detail)
    return response

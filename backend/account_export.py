"""Personal records for the signed-in account. Keep credentials and shared content out."""

from datetime import datetime, timezone
import json

from flask import Response, abort, g

from .accounts import PERMISSIONS, database, load_account
from .rules import policy_values, saved_preferences
from .search import search_layout
from .sync import export_sync


def owned_playlists(db, uid):
    playlists = {}
    for row in db.execute("""
        SELECT p.id, p.title, p.description, p.creator, p.creator_id, p.view_count, p.metadata_updated,
               p.videos_updated, o.mode, o.sequence
        FROM playlists p LEFT JOIN playlist_orders o ON o.playlist_id = p.id AND o.viewer = 0
        WHERE p.owner_id = ? ORDER BY p.id
    """, (uid,)):
        playlist = dict(row)
        # A manually entered count can exceed JavaScript's exact integer range.
        if playlist["view_count"] is not None and playlist["view_count"] >= 2**53:
            playlist["view_count"] = str(playlist["view_count"])
        mode, sequence = playlist.pop("mode"), playlist.pop("sequence")
        playlist["shared_order"] = {"mode": mode or "source", "sequence": json.loads(sequence or "[]")}
        playlist["items"] = []
        playlists[row["id"]] = playlist
    for key, entry, video in db.execute("""
        SELECT i.playlist_id, i.id, i.video_id FROM playlist_items i JOIN playlists p ON p.id = i.playlist_id
        WHERE p.owner_id = ? ORDER BY i.playlist_id, i.position, i.id
    """, (uid,)):
        playlists[key]["items"].append({"entry_id": entry, "video_id": video})
    return list(playlists.values())


def downloads(db, uid):
    fields = ("video_id", "key", "action", "expected_id", "url", "language", "track_type", "update", "dataset", "limit")
    for row in db.execute("""
        SELECT id, kind, created, state, status, payload, user_id IS :uid AS requested_by_me
        FROM jobs WHERE user_id = :uid OR id IN (SELECT job_id FROM job_followers WHERE user_id = :uid)
        ORDER BY id
    """, {"uid": uid}):
        job = dict(row)
        params = json.loads(job.pop("payload"))
        job["request"] = {key: params[key] for key in fields if key in params}
        job["requested_by_me"] = bool(job["requested_by_me"])
        yield job


def account_data(db):
    uid = g.user["id"]

    def rows(query):
        return [dict(row) for row in db.execute(query, (uid,))]

    overrides = db.execute("SELECT watch, download, comments, custom_css FROM users WHERE id = ?", (uid,)).fetchone()
    limits = db.execute("SELECT hourly, daily, weekly, monthly FROM download_limits WHERE user_id = ?", (uid,)).fetchone()
    style = db.execute("SELECT css FROM user_styles WHERE user_id = ?", (uid,)).fetchone()
    orders = rows("SELECT playlist_id, mode, sequence FROM playlist_orders WHERE viewer = ? ORDER BY playlist_id")
    for order in orders:
        order["sequence"] = json.loads(order["sequence"])
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "id": uid, "username": g.user["username"], "admin": g.admin,
            "category_id": g.user["category_id"], "category": g.user["category"],
            "permissions": {key: key in g.permissions for key in PERMISSIONS},
            "permission_overrides": {key: bool(overrides[key]) for key in PERMISSIONS if overrides[key] is not None},
            "download_limits": dict(limits) if limits else {},
        },
        "preferences": {"custom_css": style["css"] if style else "", "search_layout": search_layout()},
        "sync": export_sync(db, uid),
        "channel_bells": rows("SELECT channel_id, since, seen FROM channel_bells WHERE user_id = ? ORDER BY channel_id"),
        "playlists": owned_playlists(db, uid),
        "clips": rows("SELECT id, name, video_id, start_ms, end_ms, created FROM clips WHERE user_id = ?"),
        "playlist_orders": orders,
        "recommendations": {
            "preferences": saved_preferences(),
            "exclusions": rows("""
                SELECT kind, target, label FROM exclusions WHERE scope = 'mine:' || ? ORDER BY id
            """),
            "locked_exclusions": rows("""
                SELECT kind, target, label FROM exclusions WHERE scope = 'user:' || ? AND visible ORDER BY id
            """),
            "rule_limits": [policy_values(row) for row in rows("""
                SELECT rule, enabled, minimum, maximum FROM rule_policy WHERE scope = 'user:' || ? ORDER BY rule
            """)],
            "consent": dict(db.execute("SELECT rule, mode FROM signal_consent WHERE user_id = ?", (uid,))),
            "samples": rows("""
                SELECT rule, sample, video_id, value, playlist_id FROM signal_samples WHERE user_id = ? ORDER BY id
            """),
        },
        "downloads": list(downloads(db, uid)),
        "activity": rows("SELECT created, kind, action, status FROM events WHERE user_id = ? ORDER BY id"),
    }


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

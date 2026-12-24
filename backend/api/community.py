"""Viewer-owned clips, channel alerts and duplicate moderation."""

from flask import abort, url_for

from ..accounts import database
from ..duplicates import file_report, pending_reports, review_report
from ..library import sync_library
from ..notifications import inbox, notification_summary, update_bell
from ..playback import create_clip, owned_clips, remove_clip, shared_clip
from .common import admin_only, api, body, bounds, page, require, strings


@api.get("/v1/clips")
def clips():
    require("session")
    limit, offset = bounds()
    return page(owned_clips(limit + 1, offset), sliced=True)


@api.post("/v1/clips")
def save_clip():
    require("session")
    fields = ("video_id", "name", "start_ms", "end_ms")
    data = body(*fields, required=fields)
    if (not isinstance(data["video_id"], str) or not isinstance(data["name"], str)
            or type(data["start_ms"]) is not int or type(data["end_ms"]) is not int):
        abort(400)
    sync_library()
    clip = create_clip(data["video_id"], data["name"], data["start_ms"], data["end_ms"])
    return clip, 201, {"Location": url_for(".clip", clip_id=clip["id"])}


@api.get("/v1/clips/<clip_id>")
def clip(clip_id):
    sync_library()
    row = database().execute("""
        SELECT video_id FROM clips c JOIN library_pages v ON v.id = c.video_id
        WHERE c.id = ? AND v.original IS NOT NULL
    """, (clip_id,)).fetchone()
    if not row:
        abort(404)
    return {"id": clip_id, "video_id": row[0], **shared_clip(row[0], clip_id)}


@api.delete("/v1/clips/<clip_id>")
def delete_clip(clip_id):
    require("session")
    remove_clip(clip_id)
    return "", 204


@api.get("/v1/notifications")
def notification_count():
    require("session")
    return notification_summary()


@api.put("/v1/channels/<channel_id>/notifications")
def bell(channel_id):
    require("session")
    enabled = body("enabled", required=("enabled",))["enabled"]
    if not isinstance(enabled, bool):
        abort(400)
    return update_bell(channel_id, enabled)


@api.get("/v1/notifications/inbox")
def notifications():
    require("session")
    return inbox()


@api.post("/v1/notifications/read")
def mark_read():
    require("session")
    return inbox(mark_read=True)


def is_channel(kind):
    if kind not in ("channel", "video"):
        abort(400)
    return kind == "channel"


@api.post("/v1/duplicates")
def report():
    require("session")
    data = strings("kind", "first_id", "second_id")
    return file_report(data["first_id"], data["second_id"], channel=is_channel(data["kind"]))


@api.get("/v1/admin/duplicates")
@admin_only
def duplicate_reports():
    limit, offset = bounds()
    reports, more = pending_reports(limit, offset)
    return {"items": reports, "pagination": {"limit": limit, "offset": offset, "more": more}}


@api.post("/v1/admin/duplicates/<kind>/<int:report_id>")
@admin_only
def review(kind, report_id):
    if report_id >= 2**63:
        abort(404)
    data = strings("decision", "keep", required=("decision",))
    sync_library()
    return {"message": review_report(report_id, data["decision"], data.get("keep"), channel=is_channel(kind))}

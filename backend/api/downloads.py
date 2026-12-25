"""Validate download requests and submit them to the shared job queue."""

import json

from flask import abort, g, url_for

from ..accounts import FormError, database
from ..channels import request_channel
from ..download import request_video
from ..jobs import VISIBLE_JOB, availability, queue_entries, request_job, worker_for
from ..library import canonical_id
from ..playlists import request_playlist
from ..sources import VIDEO_ID
from .common import api, body, bounds, error, page, require

VIDEO_KINDS = ("video", "metadata", "comments", "thumbnail", "subtitles", "dub")


def queue(kind, **params):
    try:
        job_id, joined = request_job(kind, params)
    except FormError as exc:
        data, status = error(429, str(exc))
        return data, status, {"Retry-After": "60"}
    worker_for(kind).start()
    location = url_for(".job", job_id=job_id)
    return {"id": job_id, "url": location, "joined": joined}, 202, {"Location": location, "Retry-After": "2"}


@api.post("/v1/downloads")
def download():
    require("downloads:write")
    data = body("kind", "video_id", "language", "channel", "playlist_id", "action", required=("kind",))
    if not all(isinstance(v, str) and v.strip() for v in data.values()):
        abort(400)
    kind = data.pop("kind")
    if kind in VIDEO_KINDS:
        if kind == "comments":
            require("comments:read")
        key = data.pop("video_id", "")
        language = data.pop("language", "") if kind in ("dub", "subtitles") else ""
        if data or not VIDEO_ID.fullmatch(key):
            abort(400)
        key = canonical_id(database(), key)
        result = request_video(key, "watch" if kind == "video" else kind, language, queue)
        if result is None:
            return {"cached": True, "result": {"video_id": key}}
    elif kind == "playlist":
        action = data.get("action", "discover")
        if data.keys() - {"action", "playlist_id"} or "playlist_id" not in data:
            abort(400)
        result = request_playlist(data["playlist_id"], action, queue)
    elif kind == "channel":
        action = data.get("action", "add")
        if (data.keys() - {"action", "channel"} or "channel" not in data
                or action not in ("add", "discover", "shorts", "metadata", "videos")):
            abort(400)
        existing = data["channel"] if action in ("metadata", "videos") else None
        result = request_channel(existing, action, data["channel"], queue)
    else:
        abort(400)
    if isinstance(result, dict):
        return {"cached": True, "result": result}
    return result


def visible_jobs(job_id=None):
    require("downloads:write")
    limit, offset = bounds() if job_id is None else (1, 0)
    return database().execute(f"""
        SELECT j.id, j.kind, j.state, j.created, j.payload, j.result, j.status FROM jobs j
        WHERE {VISIBLE_JOB} AND (:admin_jobs OR j.kind NOT IN ('youniverse', 'storage'))
          AND (:comments OR j.kind != 'comments')
          AND (:job IS NULL OR j.id = :job) ORDER BY j.id DESC LIMIT :limit OFFSET :offset
    """, {"uid": g.user["id"], "admin": g.admin, "comments": "comments:read" in g.scopes,
          "admin_jobs": g.admin and "session" in g.scopes, "job": job_id, "limit": limit + 1, "offset": offset})


def job_data(row):
    payload = json.loads(row["payload"])
    item = {field: row[field] for field in ("id", "state", "created")}
    item["kind"] = {"watch": "video", "shorts": "channel"}.get(row["kind"], row["kind"])
    for field in ("video_id", "language", "action", "dataset", "limit"):
        if field in payload:
            item[field] = payload[field]
    if "key" in payload:
        item["playlist_id"] = payload["key"]
    if "expected_id" in payload:
        item["channel"] = payload["expected_id"] or payload["url"]
    if row["state"] == "failed":
        item["status"] = row["status"]
        item["error"] = {"code": "download_failed", "message": json.loads(row["result"])["error"]}
    elif row["state"] == "done":
        item["status"] = row["status"]
        item["result"] = json.loads(row["result"]) or {}
    if row["kind"] == "watch":
        video = database().execute("SELECT original, has_info FROM videos WHERE id = ?", (item["video_id"],)).fetchone()
        item.update(downloaded=bool(video and video["original"]), has_info=bool(video and video["has_info"]))
    return item


@api.get("/v1/jobs")
def jobs():
    return page(visible_jobs(), job_data, sliced=True)


@api.get("/v1/jobs/<int:job_id>")
def job(job_id):
    row = visible_jobs(job_id).fetchone()
    if not row:
        abort(404)
    data = job_data(row)
    if row["state"] in ("queued", "running"):
        worker_for(row["kind"]).start()
        return data, 200, {"Retry-After": "2"}
    return data


@api.get("/v1/jobs/availability")
def job_availability():
    require("downloads:write")
    return availability()


@api.get("/v1/queue")
def recent_requests():
    require("session")
    return {"items": queue_entries()}

"""Validate download requests and submit them to the shared job queue."""

import json

from flask import abort, g, url_for

from ..accounts import FormError, database, transaction
from ..channels import request_channel
from ..download import request_video, watch_cached
from ..jobs import QueueBusy, VISIBLE_JOB, availability, enqueue, permitted, queue_entries, request_job, worker_for
from ..library import canonical_id
from ..playlists import request_playlist
from ..sources import VIDEO_ID
from .common import DOWNLOAD_BATCH, admin_only, api, body, bounds, error, page, require, video_ids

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
                or action not in ("add", "discover", "shorts", "metadata", "videos", "playlists")):
            abort(400)
        existing = data["channel"] if action in ("metadata", "videos", "playlists") else None
        result = request_channel(existing, action, data["channel"], queue)
    else:
        abort(400)
    if isinstance(result, dict):
        return {"cached": True, "result": result}
    return result


@api.post("/v1/downloads/batch")
def download_batch():
    """Commit the accepted prefix so the caller can resume at the first blocked video."""
    require("downloads:write")
    data = body("video_ids", "mode")
    keys = video_ids(data.get("video_ids"), DOWNLOAD_BATCH)
    mode = data.get("mode", "normal")
    if mode not in ("normal", "up_next", "background"):
        abort(400)
    uid = g.user["id"]
    result = {"processed": 0, "queued": 0, "joined": 0, "cached": 0}
    # Check each destination once, outside the queue's write lock. A merge can
    # change the destination before enqueue, so resolve IDs again in the transaction.
    destinations = {canonical_id(database(), key) for key in keys}
    cached = {key for key in destinations if watch_cached(key)}
    with transaction() as db:
        user = permitted(db, uid, "watch")
        if not user:
            abort(403)
        for index, key in enumerate(keys):
            key = canonical_id(db, key)
            if key in cached:
                result["cached"] += 1
            else:
                try:
                    background = mode == "background" or (mode == "up_next" and index > 0)
                    _, joined = enqueue(db, uid, user["category_id"], "watch", {"video_id": key},
                                        background=background)
                except FormError as exc:
                    result["message"] = str(exc)
                    if isinstance(exc, QueueBusy):
                        result["retry_after"] = 60
                    break
                result["joined" if joined else "queued"] += 1
            result["processed"] += 1
    if result["queued"] or result["joined"]:
        worker_for("watch").start()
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
    kinds = {"watch": "video", "shorts": "channel", "channel_playlists": "channel"}
    item["kind"] = kinds.get(row["kind"], row["kind"])
    for field in ("video_id", "language", "action", "dataset", "limit"):
        if field in payload:
            item[field] = payload[field]
    if "key" in payload:
        item["playlist_id"] = payload["key"]
    if "expected_id" in payload:
        item["channel"] = payload["expected_id"] or payload["url"]
    if row["state"] == "running" and row["result"]:
        item["progress"] = json.loads(row["result"])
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
    return queue_entries()


@api.delete("/v1/admin/queue")
@admin_only
def clear_queue():
    # Serialize with worker claims and clear both queues, including jobs beyond the visible page.
    with transaction() as db:
        removed = db.execute("DELETE FROM jobs WHERE state = 'queued'").rowcount
    return {"removed": removed}

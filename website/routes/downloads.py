"""Adapt pre-v1 download URLs to the shared asynchronous job queue."""

from time import monotonic, sleep

from flask import Blueprint, abort, g, render_template, request, url_for

from ..client import call, read_json, segment, send

jobs = Blueprint("jobs", __name__)
channels = Blueprint("channels", __name__)


def init_app(app):
    app.post("/watch/download/<video_id>")(download_video)
    app.post("/watch/<video_id>/<asset>")(update_asset)


def pending(job_id, **progress):
    return {"id": job_id, **progress}, 202, {"Location": url_for("jobs.status", job_id=job_id), "Retry-After": "2"}


def submit(kind, **fields):
    if "download" not in g.permissions:
        abort(403)
    # The legacy watch URL uses 404 for a malformed video ID.
    data = call("/downloads", method="POST", data={"kind": kind, **fields}, allow=(400,) if kind == "video" else ())
    if data is None:
        abort(404)
    if data.get("cached"):
        return data["result"] if kind in ("channel", "playlist") else ("", 204)
    if data["joined"] or "respond-async" in request.headers.get("Prefer", ""):
        return pending(data["id"])
    # Older forms expect a completed result for short operations. Fall back
    # to the existing polling contract if the provider takes a long time.
    return job_response(data["id"], wait=True)


def download_video(video_id):
    if request.headers.get("X-MyTube") != "watch":
        abort(403)
    return submit("video", video_id=video_id)


def update_asset(video_id, asset):
    if asset not in ("metadata", "thumbnail", "comments", "subtitles", "dub"):
        abort(404)
    fields = {"video_id": video_id}
    if asset in ("subtitles", "dub"):
        fields["language"] = request.form.get("language", "").strip()
    return submit(asset, **fields)


@channels.post("/channels")
@channels.post("/channels/<channel_id>/<action>")
def update(channel_id=None, action="add"):
    if "download" not in g.permissions:
        abort(403)
    if channel_id is None:
        if request.form.get("mode") in ("discover", "shorts"):
            action = request.form["mode"]
        channel_id = request.form.get("channel", "")
    elif action == "shorts":
        call("/channels/" + segment(channel_id))
    elif action not in ("metadata", "videos"):
        abort(404)
    return submit("channel", channel=channel_id, action=action)


@jobs.get("/jobs/<int:job_id>")
def status(job_id):
    return job_response(job_id)


def job_response(job_id, *, wait=False):
    deadline = monotonic() + 30
    while True:
        response = send("GET", f"/jobs/{job_id}")
        if response.status_code != 200:
            return response
        job = read_json(response)
        if job["state"] == "failed":
            return {"error": job["error"]["message"]}, job["status"]
        if job["state"] == "done":
            return ("", 204) if job["status"] == 204 else job["result"]
        if not wait or monotonic() >= deadline:
            if job["kind"] == "video":
                return pending(job_id, has_info=job["has_info"], local=job["downloaded"])
            return pending(job_id)
        sleep(int(response.headers.get("Retry-After", "2")))


@jobs.get("/jobs/availability")
def availability():
    return call("/jobs/availability")


@jobs.get("/settings/queue")
def queue():
    return render_template("queue.html", rows=call("/queue")["items"])

"""Clips and diagnostics for local playback."""

import json
import re
import secrets
import subprocess

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from .accounts import database, transaction
from .catalog import AUDIO, QUALITY, public_asset
from .library import sync_library, video_thumbnail
from .sources import VIDEO_ID, folder_name
from .storage import video_folder

playback = Blueprint("playback", __name__)


def clip_url(video_id, clip_id):
    return url_for("watch", v=video_id, clip=clip_id)


def shared_clip(video_id, clip_id):
    row = database().execute("""
        SELECT name, start_ms, end_ms FROM clips WHERE id = ? AND video_id = ?
    """, (clip_id, video_id)).fetchone()
    if not row:
        abort(404)
    return {**row, "url": clip_url(video_id, clip_id)}


@playback.post("/clips")
def save_clip():
    key = request.form.get("video_id", "")
    name = request.form.get("name", "").strip()
    if not VIDEO_ID.fullmatch(key) or not 1 <= len(name) <= 100 or not name.isprintable():
        abort(400)
    times = [request.form.get(field, "") for field in ("start_ms", "end_ms")]
    if not all(re.fullmatch(r"[0-9]{1,12}", value) for value in times):
        abort(400)
    start, end = map(int, times)
    with transaction() as db:
        row = db.execute("""
            SELECT duration FROM library_pages WHERE id = ? AND original IS NOT NULL
        """, (key,)).fetchone()
        if not row:
            abort(404)
        # Providers can round a duration down to whole seconds.
        limit = (row["duration"] or 0) * 1000
        if end - start < 100 or (limit and (start >= limit or end >= limit + 1000)):
            abort(400)
        token = secrets.token_urlsafe(16)
        db.execute("""
            INSERT INTO clips (id, user_id, video_id, name, start_ms, end_ms) VALUES (?, ?, ?, ?, ?, ?)
        """, (token, g.user["id"], key, name, start, end))
    return {"url": clip_url(key, token)}, 201


@playback.get("/clips")
def clips():
    sync_library()
    items = []
    for row in database().execute("""
        SELECT c.*, v.title, v.thumbnail, v.original, v.cached_thumbnail
        FROM clips c JOIN video_cards v ON v.id = c.video_id
        WHERE c.user_id = ? ORDER BY c.created DESC, c.rowid DESC
    """, (g.user["id"],)):
        item = {key: row[key] for key in ("id", "name", "start_ms", "end_ms")}
        if row["original"]:
            key = row["video_id"]
            item.update(title=row["title"] or key, thumbnail=video_thumbnail(key, row), url=clip_url(key, row["id"]))
        items.append(item)
    return render_template("clips.html", clips=items, data={})


@playback.post("/clips/<token>/delete")
def delete_clip(token):
    with transaction() as db:
        if not db.execute("DELETE FROM clips WHERE id = ? AND user_id = ?", (token, g.user["id"])).rowcount:
            abort(404)
    return redirect(url_for("playback.clips"))


@playback.get("/watch/<video_id>/stats")
def stats(video_id):
    """Probe just the selected local tracks, never a supplied path or URL."""
    if not VIDEO_ID.fullmatch(video_id):
        abort(404)
    row = database().execute("SELECT original FROM videos WHERE id = ?", (video_id,)).fetchone()
    if not row or not row["original"]:
        abort(404)
    folder = video_folder(video_id)
    name = request.args.get("file", row["original"])
    prefix = folder_name(video_id) + "."
    if name != row["original"] and not QUALITY.fullmatch(name.removeprefix(prefix)):
        abort(404)
    asset = public_asset(folder.parent, video_id, name)
    if not asset:
        abort(404)
    audio = None
    if dub := request.args.get("dub"):
        audio = public_asset(folder.parent, video_id, dub) if AUDIO.fullmatch(dub.removeprefix(prefix)) else None
        if not audio:
            abort(404)
    result = probe(asset)
    result["size"] = asset.stat().st_size
    if audio:
        result["audio"] = probe(audio).get("audio")
    return result


def probe(asset):
    try:
        output = subprocess.run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-format_whitelist",
            "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,ogg,mp3", "-show_entries",
            "stream=codec_type,codec_name,color_space,color_transfer,color_primaries,pix_fmt",
            "-of", "json", str(asset),
        ], capture_output=True, check=True, timeout=5)
        streams = json.loads(output.stdout)["streams"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return {}
    result = {}
    for stream in streams:
        kind = stream.get("codec_type")
        if kind not in ("video", "audio") or kind in result:
            continue
        result[kind] = stream.get("codec_name")
        if kind == "video":
            fields = ("color_primaries", "color_transfer", "color_space", "pix_fmt")
            result["color"] = " / ".join(dict.fromkeys(stream[k] for k in fields if stream.get(k)))
    return result

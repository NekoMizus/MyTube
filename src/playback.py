"""Clips, Shorts and diagnostics for local playback."""

import json
import re
import secrets
import subprocess

from flask import Blueprint, abort, g, redirect, render_template, request, send_from_directory, url_for

from .accounts import database, transaction
from .catalog import AUDIO, QUALITY, public_asset
from .library import (VISIBLE_CARDS, canonical_id, card, channel_profiles, preview_card,
                      preview_filename, resolve_creators, sync_library, video_thumbnail)
from .links import watch_link
from .recommendations import filter_suggestions
from .sources import SHORT_URL, VIDEO_ID, YOUTUBE_ID, folder_name
from .storage import video_folder

playback = Blueprint("playback", __name__)


def clip_url(video_id, clip_id):
    return watch_link(video_id, clip=clip_id)


def shared_clip(video_id, clip_id):
    row = database().execute("""
        SELECT name, start_ms, end_ms FROM clips WHERE id = ? AND video_id = ?
    """, (clip_id, video_id)).fetchone()
    if not row:
        abort(404)
    return {**row, "url": clip_url(video_id, clip_id)}


@playback.post("/clips")
def save_clip():
    times = [request.form.get(field, "") for field in ("start_ms", "end_ms")]
    if not all(re.fullmatch(r"[0-9]{1,12}", value) for value in times):
        abort(400)
    clip = create_clip(request.form.get("video_id", ""), request.form.get("name", ""), *map(int, times))
    return {"url": clip["url"]}, 201


def create_clip(key, name, start, end):
    name = name.strip()
    if not VIDEO_ID.fullmatch(key) or not 1 <= len(name) <= 100 or not name.isprintable():
        abort(400)
    if not 0 <= start < end < 10**12:
        abort(400)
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
    return {"id": token, "video_id": key, "name": name, "start_ms": start, "end_ms": end, "url": clip_url(key, token)}


@playback.get("/clips")
def clips():
    return render_template("clips.html", clips=list(owned_clips()), data={})


def owned_clips(limit=-1, offset=0):
    sync_library()
    for row in database().execute("""
        SELECT c.*, v.title, v.thumbnail, v.original, v.cached_thumbnail
        FROM clips c JOIN video_cards v ON v.id = c.video_id
        WHERE c.user_id = ? ORDER BY c.created DESC, c.rowid DESC LIMIT ? OFFSET ?
    """, (g.user["id"], limit, offset)):
        item = {key: row[key] for key in ("id", "name", "start_ms", "end_ms")}
        if row["original"]:
            key = row["video_id"]
            item.update(video_id=key, title=row["title"] or key, thumbnail=video_thumbnail(key, row), url=clip_url(key, row["id"]))
        yield item


@playback.post("/clips/<token>/delete")
def delete_clip(token):
    remove_clip(token)
    return redirect(url_for("playback.clips"))


def remove_clip(token):
    with transaction() as db:
        if not db.execute("DELETE FROM clips WHERE id = ? AND user_id = ?", (token, g.user["id"])).rowcount:
            abort(404)


@playback.get("/shorts")
@playback.get("/shorts/<video_id>")
def shorts(video_id=None):
    sync_library()
    db = database()
    key = video_id or request.args.get("v")
    if key is not None:
        if match := SHORT_URL.fullmatch(key.strip()):
            key = match[1]
        if not YOUTUBE_ID.fullmatch(key):
            abort(404)
        kept = canonical_id(db, key)
        if kept != key:
            if YOUTUBE_ID.fullmatch(kept):
                return redirect(url_for("playback.shorts", video_id=kept))
            return redirect(url_for("watch", v=kept))
    return render_template("shorts.html", data=shorts_data(key))


def shorts_data(key):
    db = database()
    allow_download = "download" in g.permissions
    candidates = {row["id"]: card(row) for row in db.execute(f"""
        SELECT *, 1 AS is_short FROM library_pages WHERE id IN (SELECT id FROM videos WHERE is_short = 1)
        AND ({VISIBLE_CARDS}) ORDER BY original IS NULL, timestamp DESC, list_position, id
    """, (allow_download,))}
    if allow_download:
        for row in db.execute("""
            SELECT * FROM library_related WHERE json_extract(details, '$.is_short') = 1 ORDER BY video_id, position
        """):
            if row["id"] not in candidates:
                candidates[row["id"]] = card(row, suggestion=True)
    videos = filter_suggestions(candidates.values())
    if key and not any(item["id"] == key for item in videos):
        row = db.execute("SELECT * FROM video_cards WHERE id = ?", (key,)).fetchone()
        if not allow_download and (not row or not row["original"]):
            abort(403)
        videos.insert(0, card(row) if row else preview_card(db, key))
    channels = channel_profiles(allow_download)
    resolve_creators(videos, channels)
    return {"videos": videos, "selected": key, "channels": channels}


@playback.get("/watch/<video_id>/stats")
def stats(video_id):
    return stream_stats(video_id)


def stream_stats(video_id):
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


def chat_messages(video_id, start):
    # Bound each second separately so a busy moment doesn't cut off the rest of the page.
    rows = database().execute("""
        SELECT playback_time, substr(text, 1, 512) FROM (
            SELECT *, row_number() OVER (
                PARTITION BY CAST(playback_time AS INTEGER) ORDER BY playback_time, position
            ) AS ordinal
            FROM chat_replay WHERE video_id = ? AND playback_time >= ? AND playback_time < ?
        ) WHERE ordinal <= 64 ORDER BY playback_time, position
    """, (video_id, start, start + 120))
    return rows


def serve_media(video_id, filename):
    try:
        folder = video_folder(video_id)
    except ValueError:
        abort(404)
    if filename is None:
        filename = preview_filename(video_id)
        if not filename:
            abort(404)
    asset = public_asset(folder.parent, video_id, filename)
    if asset is None:
        abort(404)
    return send_from_directory(asset.parent, asset.name, conditional=True)

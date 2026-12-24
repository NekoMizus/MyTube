"""Shared snapshots for first-party clients and server-rendered pages."""

from flask import abort, g, request

from ..accounts import database
from ..library import (canonical_id, first_video, home_data, index_download, library_choices,
                       sidebar_data, sync_library, watch_data)
from ..notifications import notification_summary
from ..playback import shared_clip, shorts_data
from ..playlists import playback as playlist_playback
from ..recommendations import feed_settings, scoring_settings
from ..sources import VIDEO_ID, YOUTUBE_ID
from ..storage import video_folder
from .catalog import flag
from .common import api, require


def video_redirects():
    """Resolve client-side history and saved links without uploading either list."""
    return dict(database().execute("""
        SELECT m.source_id, m.kept_id FROM video_merges m JOIN videos v ON v.id = m.kept_id
        WHERE ? OR v.original IS NOT NULL
    """, ("download" in g.permissions,)))


def channel_destination(channel, selected):
    if not channel:
        return channel, None
    db = database()
    source = db.execute("""
        SELECT id, page_id, mode FROM channel_sources
        WHERE (id = :key OR handle = :key COLLATE NOCASE) AND
              (:download OR page_id IN (SELECT page_id FROM local_channel_pages))
        ORDER BY id = :key DESC LIMIT 1
    """, {"key": channel, "download": "download" in g.permissions}).fetchone()
    if not source or not source["mode"]:
        return channel, selected
    if source["mode"] != "tabs":
        return source["page_id"], None
    # A saved tab link may predate another group merge.
    if not selected or not db.execute("""
        SELECT 1 FROM channel_merges WHERE source_id = ? AND kept_id = ?
    """, (selected, source["page_id"])).fetchone():
        selected = source["id"]
    return source["page_id"], selected


@api.get("/v1/navigation")
def navigation():
    require("session")
    refresh = flag("refresh") is not False
    if refresh:
        sync_library()
    first = first_video(refresh=refresh)
    return {**sidebar_data("download" in g.permissions), "redirects": video_redirects(), "first": first,
            "notifications": notification_summary()}


@api.get("/v1/library/choices")
def choices():
    return {"videos": list(library_choices("download" in g.permissions))}


@api.get("/v1/library/recommendations")
def comparisons():
    require("session")
    settings = scoring_settings()
    videos = [] if settings["weights"]["random"] else home_data(allow_download="download" in g.permissions)["videos"]
    return {"user": g.user["id"], "videos": videos, **settings}


@api.get("/v1/home")
def home():
    require("session")
    feed = request.args.get("feed")
    if feed not in (None, "history", "downloads", "subscriptions", "saved", "liked"):
        abort(400)
    channel, source = channel_destination(request.args.get("channel", "").strip(), request.args.get("source"))
    data = home_data(allow_download="download" in g.permissions, channel=channel, feed=feed)
    return {**data, "channel": channel, "source": source, "user": g.user["id"],
            "settings": feed_settings("home")}


def watch_view(video_id, mode):
    if not VIDEO_ID.fullmatch(video_id):
        abort(404)
    try:
        folder = video_folder(video_id)
    except ValueError:
        abort(404)
    if folder.is_dir():
        index_download(folder)
    can_download = "download" in g.permissions
    clip = shared_clip(video_id, request.args["clip"]) if "clip" in request.args else None
    data = watch_data(video_id, allow_download=can_download, allow_comments="comments" in g.permissions,
                      player_only=mode == "player", short=mode == "short")
    if not data:
        return None
    complete = data["video"]["local"] and data["has_info"]
    image = data["video"]["thumbnail"]
    data["needs_download"] = can_download and not complete
    data["needs_thumbnail"] = can_download and complete and (not image or image.partition("?")[0].endswith(".poster.webp"))
    if clip:
        data["clip"] = clip
    if mode == "full":
        data["playlist"] = playlist_playback(request.args.get("list"), video_id)
    return data


@api.get("/v1/watch/<video_id>")
def watch(video_id):
    require("session")
    mode = request.args.get("mode", "full")
    if mode not in ("full", "player", "short"):
        abort(400)
    sync_library()
    data = watch_view(canonical_id(database(), video_id), mode)
    if not data:
        abort(404)
    if mode == "full":
        data["settings"] = feed_settings("watch")
    return {"user": g.user["id"], **data}


@api.get("/v1/shorts")
def shorts():
    require("session")
    key = request.args.get("v")
    if key is not None and not YOUTUBE_ID.fullmatch(key):
        abort(400)
    sync_library()
    if key:
        key = canonical_id(database(), key)
    return {**shorts_data(key), "user": g.user["id"],
            "settings": feed_settings("shorts")}

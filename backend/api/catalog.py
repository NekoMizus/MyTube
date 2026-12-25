"""Public representations of catalog entries and their playable assets."""

import json

from flask import abort, g, request

from ..accounts import database
from ..catalog import COMMENT_FLAGS
from ..channel_playlists import directory as playlist_directory
from ..channels import cached_artwork
from ..library import (WATCH_FIELDS, canonical_id, card, channel_profiles, chapters, library_cards, preview_card,
                       media_url, read_comments, refresh_playback, related_listing, related_page, search_library, sync_library,
                       watch_card, watch_data)
from ..playback import chat_messages, serve_media, stream_stats
from ..search import SOURCES, checked_query, provider_search
from ..sources import VIDEO_ID, YOUTUBE_ID
from ..sponsorblock import sponsor_segments
from ..youniverse import seeded_listing
from .common import MEDIA_LIFETIME, api, body, bounds, error, number, page, require


def summary(item):
    key = item["id"]
    data = {k: item[k] for k in ("timestamp", "upload_date", "duration", "view_count", "topic", "entry_id", "unknown_channel")
            if k in item}
    return dict(data, id=key, provider="nico" if key.startswith("nv:") else "youtube",
                title=item["title"], downloaded=item["local"], is_short=bool(item.get("is_short")),
                thumbnail=item.get("thumbnail") or None, preview_url=preview_url(item),
                channel={"id": item.get("channel_id"), "name": item.get("channel"),
                         "handle": item.get("uploader_id"), "avatar": item.get("avatar"),
                         "verified": bool(item.get("channel_is_verified"))})


def preview_url(item):
    return media_url(item["id"]) if item["local"] else None


def flag(name):
    value = request.args.get(name)
    if value is not None and value not in ("true", "false"):
        abort(400)
    return None if value is None else value == "true"


def channel_key(value):
    row = database().execute("""
        SELECT page_id FROM channel_sources
        WHERE (id = ? OR handle = ? COLLATE NOCASE)
          AND (? OR page_id IN (SELECT page_id FROM local_channel_pages))
        ORDER BY id = ? DESC, id LIMIT 1
    """, (value, value, "download" in g.permissions, value)).fetchone()
    if not row:
        abort(404)
    return row[0]


@api.get("/v1/videos")
@api.get("/v1/channels/<channel_id>/videos")
def videos(channel_id=None):
    limit, offset = bounds()
    provider = request.args.get("provider")
    if provider is not None and provider not in SOURCES:
        abort(400)
    downloaded, short = flag("downloaded"), flag("short")
    sync_library()
    channel = channel_id or request.args.get("channel")
    rows = library_cards("download" in g.permissions, channel=channel_key(channel) if channel else None,
                         provider=provider, downloaded=downloaded, short=short, limit=limit + 1, offset=offset)
    return page(rows, lambda row: summary(card(row)), sliced=True)


def visible_video(value, *, local=False):
    db = database()
    key = canonical_id(db, value)
    listings = not local and "download" in g.permissions
    if db.execute("SELECT 1 FROM videos WHERE id = ? AND (? OR original IS NOT NULL)",
                  (key, listings)).fetchone():
        return key
    if listings and (related_listing(db, key) or seeded_listing(key)):
        return key
    return None


def video_key(value, *, local=False, refresh=False):
    if not VIDEO_ID.fullmatch(value):
        abort(404)
    sync_library()
    if refresh:
        refresh_playback(canonical_id(database(), value))
    key = visible_video(value, local=local)
    if not key:
        abort(404)
    return key


def details(key):
    row = database().execute(WATCH_FIELDS + " WHERE c.id = ?", (key,)).fetchone()
    return watch_card(row) if row else preview_card(database(), key)


@api.post("/v1/library/resolve")
def resolve_videos():
    """Refresh a page of device-held IDs in one request, without saving a list."""
    ids = body("ids", required=("ids",))["ids"]
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 100
            or not all(isinstance(value, str) and VIDEO_ID.fullmatch(value) for value in ids)):
        abort(400)
    sync_library()
    keys = {value: visible_video(value) for value in set(ids)}
    cards = {key: summary(details(key)) for key in set(keys.values()) if key}
    return {"items": [{"requested_id": value, "video": cards.get(keys[value])} for value in ids]}


@api.get("/v1/videos/<video_id>")
def video(video_id):
    key = video_key(video_id)
    item = details(key)
    fields = ("language", "height", "fps", "description", "tags", "like_count", "comment_count")
    return {**summary(item), **{k: item[k] for k in fields if k in item}, "chapters": chapters(key)}


@api.get("/v1/videos/<video_id>/playback")
def playback(video_id):
    key = video_key(video_id, refresh=True)
    data = watch_data(key, allow_download="download" in g.permissions, allow_comments=False, player_only=True)
    if not data:
        abort(404)
    item = data.pop("video")
    return dict(data, id=key, downloaded=item["local"], poster=item["poster"], previews=item["previews"],
                preview_url=preview_url(item), expires_in=MEDIA_LIFETIME)


@api.get("/v1/videos/<video_id>/comments")
def comments(video_id):
    require("comments:read")
    limit, offset = bounds()
    fields = ("id", "parent", "author", "avatar", "text", "like_count", "timestamp", "playback_time", *COMMENT_FLAGS)
    rows = read_comments(video_key(video_id), limit + 1, offset)
    return page(rows, lambda row: {k: row[k] for k in fields if k in row}, sliced=True)


@api.get("/v1/videos/<video_id>/chat")
def chat(video_id):
    require("comments:read")
    start = number("start", 0, 2**31 - 1)
    rows = chat_messages(video_key(video_id, local=True), start)
    return {"user": g.user["id"], "start": start, "end": start + 120, "items": [{"time": t, "text": text} for t, text in rows]}


@api.get("/v1/videos/<video_id>/related")
def related(video_id):
    bounds()
    item = details(video_key(video_id))
    return page(related_page(item, "download" in g.permissions), summary)


@api.get("/v1/videos/<video_id>/history")
def history(video_id):
    limit, offset = bounds()
    rows = database().execute("""
        SELECT recorded, snapshot FROM metadata_history WHERE video_id = ? ORDER BY id DESC LIMIT ? OFFSET ?
    """, (video_key(video_id), limit + 1, offset))

    def snapshot(row):
        data = json.loads(row["snapshot"])
        fields = ("description", "view_count", "like_count", "comment_count")
        return {"recorded": row["recorded"], **{key: data.get(key) for key in fields}}

    return page(rows, snapshot, sliced=True)


def profile(item):
    data = {"id": item["channel_id"], "name": item["channel"], "handle": item["uploader_id"],
            "avatar": item.get("avatar")}
    for field in ("banner", "description", "layout", "channel_follower_count", "channel_is_verified"):
        if field in item:
            data[field] = item[field]
    if "sources" in item:
        data["sources"] = [profile(source) for source in item["sources"]]
    return data


@api.get("/v1/channels")
def channels():
    limit, offset = bounds()
    sync_library()
    listings = "download" in g.permissions
    with database() as db:
        db.execute("BEGIN")
        ids = db.execute("""
            SELECT id FROM channels WHERE id NOT IN (SELECT source_id FROM channel_merges)
            AND (? OR id IN (SELECT page_id FROM local_channel_pages))
            ORDER BY name COLLATE NOCASE, id LIMIT ? OFFSET ?
        """, (listings, limit + 1, offset))
        return page(channel_profiles(listings, page_ids=[row[0] for row in ids]), profile, sliced=True)


@api.get("/v1/channels/<channel_id>")
def channel(channel_id):
    sync_library()
    key = channel_key(channel_id)
    profiles = channel_profiles("download" in g.permissions, key, page_ids=[key])
    if not profiles:
        abort(404)
    return profile(profiles[0])


@api.get("/v1/channels/<channel_id>/playlists")
def channel_playlists(channel_id):
    limit, offset = bounds()
    rows = playlist_directory(channel_key(channel_id), request.args.get("source"), limit + 1, offset)
    return page(rows, sliced=True)


@api.get("/v1/search")
def search():
    limit, offset = bounds()
    result = search_library(checked_query(request.args.get("q", "")), "download" in g.permissions, offset, limit)
    return {"items": [summary(item) for item in result["videos"]],
            "pagination": {"limit": limit, "offset": offset, "more": result["more"]}}


@api.post("/v1/search/<provider>")
def remote(provider):
    require("search:remote")
    query = body("q").get("q")
    if not isinstance(query, str):
        abort(400)
    result = provider_search(provider, query)
    if result is None:
        return error(502, "Source search unavailable.", "provider_unavailable")
    return {"items": [summary(item) for item in result]}


@api.get("/v1/media/<video_id>/<asset>")
def media(video_id, asset):
    if asset == "artwork":
        return cached_artwork(video_id)
    if not VIDEO_ID.fullmatch(video_id):
        abort(404)
    visible = "SELECT 1 FROM videos WHERE id = ? AND (? OR original IS NOT NULL)"
    args = (video_id, "download" in g.permissions)
    if not database().execute(visible, args).fetchone():
        # A saved link can be the first request after a manual download.
        # Avoid taking the library scan lock during normal seeks.
        sync_library()
        if not database().execute(visible, args).fetchone():
            abort(404)
    return serve_media(video_id, None if asset == "preview" else asset)


@api.get("/v1/videos/<video_id>/stats")
def stats(video_id):
    return stream_stats(video_key(video_id, local=True))


@api.get("/v1/videos/<video_id>/sponsors")
def sponsors(video_id):
    key = video_key(video_id, local=True)
    if not YOUTUBE_ID.fullmatch(key):
        abort(404)
    segments = sponsor_segments(key)
    if segments is None:
        return error(502, "SponsorBlock unavailable.", "provider_unavailable")
    return {"segments": segments}

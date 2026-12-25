"""Search the local catalog immediately and each remote source on demand."""

import subprocess

from flask import abort, g
from yt_dlp import YoutubeDL
from yt_dlp.utils import YoutubeDLError

from . import nico_channels
from .accounts import database
from .catalog import normalize_info, text
from .channels import IMAGE_URL
from .downloader_cookies import cookie_options
from .library import card
from .links import watch_link
from .providers import metadata, youtube_js
from .sources import NICO_ID, YOUTUBE_ID, remote_thumbnail

LAYOUTS = {
    "side-by-side": ("Side-by-side", "Show local results on the left and source tabs on the right."),
    "sequential": ("Sequential", "Put local results above the source tabs. Collapse either section."),
    "tabbed": ("All tabbed", "Start on Local and switch to YouTube or Nico in the same row of tabs."),
}
SOURCES = {"youtube": "YouTube", "nico": "Nico"}
RESULT_LIMIT = 20


def search_layout():
    row = database().execute("SELECT layout FROM search_preferences WHERE user_id = ?", (g.user["id"],)).fetchone()
    return row["layout"] if row else "side-by-side"


def set_search_layout(layout):
    if layout not in LAYOUTS:
        abort(400)
    with database() as db:
        db.execute("""
            INSERT INTO search_preferences (user_id, layout) VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET layout = excluded.layout
        """, (g.user["id"], layout))


def checked_query(value):
    query = value.strip()
    if not query or len(query) > 200 or "\0" in query:
        abort(400)
    return query


def youtube_search(query):
    def flat_search():
        options = {"extract_flat": True, "skip_download": True, "cachedir": False, "quiet": True,
                   "no_warnings": True, "socket_timeout": 8, "extractor_retries": 0,
                   "extractor_args": {"youtubetab": {"approximate_date": ["true"]}}}
        with YoutubeDL(options | cookie_options()) as ydl:
            return ydl.extract_info(f"ytsearch{RESULT_LIMIT}:{query}", download=False, ie_key="YoutubeSearch")

    def entries(page):
        if not isinstance(page, dict) or not isinstance(page.get("entries"), list):
            raise ValueError("Missing YouTube results")
        videos = [item for item in page["entries"][:RESULT_LIMIT] if isinstance(item, dict)
                  and YOUTUBE_ID.fullmatch(text(item.get("id")) or "")]
        if page["entries"] and not videos:
            raise ValueError("Invalid YouTube results")
        return videos

    return metadata(lambda: entries(flat_search()), lambda: entries(youtube_js("search", query, "videos")))


def nico_search(query):
    page = nico_channels.api("v2/search/video", keyword=query, sortKey="hot", sortOrder="none",
                             page=1, pageSize=RESULT_LIMIT)
    if not isinstance(page.get("items"), list):
        raise ValueError("Missing Nico results")
    entries = []
    for video in page["items"][:RESULT_LIMIT]:
        if not isinstance(video, dict) or not NICO_ID.fullmatch(text(video.get("id")) or ""):
            continue
        item = nico_channels.listing(video)
        owner = video.get("owner") or {}
        if owner.get("visibility") != "hidden" and owner.get("name"):
            item["channel"] = owner["name"]
            key = str(owner.get("id") or "")
            if owner.get("type") == "channel" and key.isdecimal():
                key = "ch" + key
            item["channel_id"] = key
        entries.append(item)
    return entries


def source_cards(entries, source):
    """Return public summaries only. Opening a result uses the normal Watch flow."""
    if not entries:
        return []
    keys = [entry["id"] for entry in entries]
    marks = ",".join("?" for _ in keys)
    # A source search can return an old ID even after its page was merged.
    known = {row["lookup_id"]: card(row) for row in database().execute(f"""
        SELECT v.id AS lookup_id, kept.is_short, c.* FROM videos v
        LEFT JOIN video_merges m ON m.source_id = v.id
        JOIN video_cards c ON c.id = coalesce(m.kept_id, v.id)
        JOIN videos kept ON kept.id = c.id
        WHERE v.id IN ({marks}) AND (m.kept_id IS NOT NULL OR v.original IS NOT NULL)
    """, keys)}
    items = {}
    for entry in entries:
        key = entry["id"]
        if key in known:
            item = known[key]
            items[item["id"]] = item
            continue
        if key in items:
            continue
        info = normalize_info(entry, key)
        channel = info.get("channel") or info.get("uploader_id")
        thumb = remote_thumbnail(key)
        if source == "nico":
            url = text(entry.get("thumbnail")) or ""
            if url.startswith(("https://img.cdn.nimg.jp/", "https://nicovideo.cdn.nimg.jp/")) and IMAGE_URL.fullmatch(url):
                thumb = url
        item = {field: info[field] for field in ("channel_id", "uploader_id", "channel_is_verified",
                                                 "duration", "timestamp", "view_count") if info.get(field) is not None}
        item.update(id=key, title=info.get("title") or key, channel=channel or SOURCES[source],
                    unknown_channel=not channel, thumbnail=thumb, local=False, url=watch_link(key))
        if info.get("is_short"):
            item["is_short"] = True
        items[key] = item
    return list(items.values())


def provider_search(source, query):
    if source not in SOURCES:
        abort(404)
    query = checked_query(query)
    try:
        entries = youtube_search(query) if source == "youtube" else nico_search(query)
        return source_cards(entries, source)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError,
            subprocess.SubprocessError, YoutubeDLError):
        return None

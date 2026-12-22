"""Source-qualified playlists, import jobs and playback order."""

from collections import defaultdict, deque
import re

from flask import Blueprint, abort, g, render_template, request, url_for
from yt_dlp import YoutubeDL

from .accounts import database, transaction
from .catalog import CHANNEL_ID, number, summary, text
from .channels import cache_images
from .jobs import submit
from .library import card, sync_library
from .providers import listing_options, metadata, youtube_js
from .sources import NICO_ID, YOUTUBE_ID

playlists = Blueprint("playlists", __name__)
YT_LIST = re.compile(r"[A-Za-z0-9_-]{1,128}")
NV_LIST = re.compile(r"[0-9]{1,18}")
LOCAL_LIST = re.compile(r"local-[0-9a-f]{32}")
ORIGINS = {"yt": "Downloaded from YouTube", "nv": "Downloaded from Nico", "local": "Locally created"}


def remote_key(site, value):
    if site == "yt" and YT_LIST.fullmatch(value) or site == "nv" and NV_LIST.fullmatch(value):
        return site + value
    abort(404)


def playlist_key(site, value):
    if site:
        return remote_key(site, value)
    fields = [name for name in ("p", "yt", "nv") if name in request.args]
    if not fields:
        return None
    if len(fields) != 1 or len(request.args.getlist(fields[0])) != 1:
        abort(400)
    name = fields[0]
    key = request.args[name]
    if name != "p":
        return remote_key(name, key)
    if LOCAL_LIST.fullmatch(key):
        return key
    if key.startswith(("yt", "nv")):
        return remote_key(key[:2], key[2:])
    return remote_key("yt", key)


def extract_playlist(key, action):
    site, remote = key[:2], key[2:]
    url = ("https://www.youtube.com/playlist?list=" if site == "yt" else "https://www.nicovideo.jp/mylist/") + remote
    options = listing_options("playlist", videos=action != "metadata")
    with YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False, ie_key="YoutubeTab" if site == "yt" else "NiconicoPlaylist")


def validate_playlist(key, action, info):
    if not isinstance(info, dict) or info.get("id") != key[2:] or not text(info.get("title")):
        raise ValueError("Unexpected playlist")
    items = []
    if action != "metadata":
        if not isinstance(info.get("entries"), (list, tuple)):
            raise ValueError("Incomplete playlist")
        for entry in info["entries"]:
            if not isinstance(entry, dict):
                raise ValueError("Incomplete playlist entry")
            video_id = text(entry.get("id")) or ""
            if key.startswith("nv") and NICO_ID.fullmatch(video_id):
                items.append(("nv:" + video_id, entry))
            elif key.startswith("yt") and YOUTUBE_ID.fullmatch(video_id):
                items.append((video_id, entry))
            else:
                raise ValueError("Unexpected playlist entry")
    return info, items


def save_listing(db, key, raw):
    channel = text(raw.get("channel")) or text(raw.get("uploader"))
    channel_id = text(raw.get("channel_id"))
    if key.startswith("nv:"):
        uid = channel_id or text(raw.get("uploader_id")) or ""
        channel_id = "nv:" + uid if re.fullmatch(r"(?:ch)?[0-9]{1,18}", uid) else None
    elif not CHANNEL_ID.fullmatch(channel_id or ""):
        channel_id = None
    if channel_id and channel:
        db.execute("INSERT OR IGNORE INTO channels (id, name) VALUES (?, ?)", (channel_id, channel))
    else:
        channel_id = None
    db.execute("""
        INSERT INTO videos (id, title, channel, channel_id, uploader_id, topic, duration, view_count,
                            timestamp, upload_date, description, like_count)
        VALUES (:id, :title, :channel, :channel_id, :uploader_id, :topic, :duration, :view_count,
                :timestamp, :upload_date, :description, :like_count)
        ON CONFLICT(id) DO UPDATE SET title = coalesce(excluded.title, title),
            channel = coalesce(excluded.channel, channel), channel_id = coalesce(channel_id, excluded.channel_id),
            uploader_id = coalesce(excluded.uploader_id, uploader_id), topic = coalesce(excluded.topic, topic),
            duration = coalesce(excluded.duration, duration), view_count = coalesce(excluded.view_count, view_count),
            timestamp = coalesce(excluded.timestamp, timestamp), upload_date = coalesce(excluded.upload_date, upload_date),
            description = coalesce(excluded.description, description), like_count = coalesce(excluded.like_count, like_count)
        WHERE NOT has_info
    """, {**summary(raw), "id": key, "channel": channel, "channel_id": channel_id,
          "description": text(raw.get("description")), "like_count": number(raw.get("like_count"))})


def replace_items(db, key, items):
    previous = defaultdict(deque)
    for row in db.execute("SELECT id, video_id FROM playlist_items WHERE playlist_id = ? ORDER BY position", (key,)):
        previous[row["video_id"]].append(row["id"])
    for position, (video_id, raw) in enumerate(items):
        save_listing(db, video_id, raw)
        if previous[video_id]:
            db.execute("UPDATE playlist_items SET position = ? WHERE id = ?", (position, previous[video_id].popleft()))
        else:
            db.execute("INSERT INTO playlist_items (playlist_id, video_id, position) VALUES (?, ?, ?)",
                       (key, video_id, position))
    db.executemany("DELETE FROM playlist_items WHERE id = ?", ((i,) for ids in previous.values() for i in ids))
    db.execute("UPDATE playlists SET videos_updated = CURRENT_TIMESTAMP, revision = revision + 1 WHERE id = ?", (key,))


def refresh_playlist(key, action):
    if action == "discover" and get_playlist(key):
        return {"id": key, "missing": 0}

    def from_dlp():
        return validate_playlist(key, action, extract_playlist(key, action))

    if key.startswith("yt"):
        info, items = metadata(from_dlp, lambda: validate_playlist(
            key, action, youtube_js("playlist", key[2:], action)))
    else:
        info, items = from_dlp()
    with transaction() as db:
        if action != "videos":
            db.execute("""
                INSERT INTO playlists (id, source, title, description, creator, creator_id, view_count)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET title = excluded.title, description = excluded.description,
                    creator = coalesce(excluded.creator, creator), creator_id = coalesce(excluded.creator_id, creator_id),
                    view_count = coalesce(excluded.view_count, view_count), metadata_updated = CURRENT_TIMESTAMP
            """, (key, key[:2], info["title"], text(info.get("description")),
                  text(info.get("channel")) or text(info.get("uploader")),
                  text(info.get("channel_id")) or text(info.get("uploader_id")), number(info.get("view_count"))))
        if action != "metadata":
            replace_items(db, key, items)
    pending = [row[0] for row in database().execute("""
        SELECT DISTINCT p.video_id FROM playlist_items p JOIN videos v ON v.id = p.video_id
        WHERE p.playlist_id = ? AND v.thumbnail IS NULL AND NOT EXISTS
            (SELECT 1 FROM thumbnails WHERE id = p.video_id)
    """, (key,))] if items else []
    return {"id": key, "missing": cache_images(pending, dict(items)) if pending else 0}


def get_playlist(key):
    return database().execute("SELECT * FROM playlists WHERE id = ?", (key,)).fetchone()


def playlist_items(key):
    rows = database().execute("""
        SELECT c.*, p.id AS entry_id FROM playlist_items p JOIN video_cards c ON c.id = p.video_id
        WHERE p.playlist_id = ? AND (? OR c.original IS NOT NULL) ORDER BY p.position
    """, (key, "download" in g.permissions))
    items = []
    for row in rows:
        item = card(row)
        item["entry_id"] = row["entry_id"]
        item["url"] = url_for("watch", v=row["id"], list=key, entry=row["entry_id"])
        items.append(item)
    return items


def playback(key, video_id):
    if not key or not (playlist := get_playlist(key)):
        return None
    items = playlist_items(key)
    entry = request.args.get("entry", type=int)
    for i, item in enumerate(items):
        if item["id"] == video_id and (entry is None or entry == item["entry_id"]):
            return {"title": playlist["title"], "url": url_for("playlists.view", p=key),
                    "items": items, "index": i}
    return None


def directory():
    rows = database().execute("""
        SELECT p.*, (SELECT count(*) FROM playlist_items i JOIN videos v ON v.id = i.video_id
                     WHERE i.playlist_id = p.id AND (:download OR v.original IS NOT NULL)) AS total,
               c.id AS cover_id, c.thumbnail, c.cached_thumbnail, c.original
        FROM playlists p LEFT JOIN video_cards c ON c.id = (
                   SELECT i.video_id FROM playlist_items i JOIN videos v ON v.id = i.video_id
                   WHERE i.playlist_id = p.id AND (:download OR v.original IS NOT NULL)
                   ORDER BY i.position LIMIT 1)
        WHERE :download OR p.source = 'local' OR c.original IS NOT NULL
        ORDER BY p.metadata_updated DESC, p.id
    """, {"download": "download" in g.permissions})
    return [dict(row) | {"cover": cover(row)} for row in rows]


def cover(row):
    if row["thumbnail"]:
        return url_for("media", video_id=row["cover_id"], filename=row["thumbnail"])
    if row["cached_thumbnail"]:
        return url_for("channels.thumbnail", key=row["cover_id"])
    return ""


@playlists.get("/playlist")
@playlists.get("/playlist/youtube/<value>", defaults={"site": "yt"})
@playlists.get("/playlist/nico/<value>", defaults={"site": "nv"})
def view(site=None, value=None):
    sync_library()
    key = playlist_key(site, value)
    if not key:
        return render_template("playlists.html", data={"videos": []}, lists=directory(), origins=ORIGINS)
    playlist = get_playlist(key)
    if not playlist:
        if LOCAL_LIST.fullmatch(key):
            abort(404)
        if "download" not in g.permissions:
            abort(403)
        return render_template("playlist.html", key=key, data={"videos": []})
    items = playlist_items(key)
    if not items and "download" not in g.permissions and playlist["source"] != "local":
        abort(403)
    return render_template("playlist.html", key=key, playlist=playlist, origin=ORIGINS[playlist["source"]],
                           cover=items[0]["thumbnail"] if items else "", data={"videos": items})


@playlists.post("/playlist/<key>/<action>")
def refresh(key, action):
    if "download" not in g.permissions:
        abort(403)
    if action not in ("discover", "metadata", "videos"):
        abort(404)
    remote_key(key[:2], key[2:])
    if action != "discover" and not get_playlist(key):
        abort(404)
    return submit("playlist", key=key, action=action)

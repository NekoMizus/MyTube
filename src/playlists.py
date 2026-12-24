"""Source-qualified playlists, import jobs and playback order."""

from collections import defaultdict, deque
import json
import re
from uuid import uuid4

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from yt_dlp import YoutubeDL

from .accounts import FormError, database, transaction
from .catalog import CHANNEL_ID, number, public_asset, save_listing_details, summary, text
from .channels import MAX_IMAGE, cache_images, save_images
from .features import sort_entries
from .jobs import submit
from .library import canonical_id, card, related_listing, sync_library, video_thumbnail
from .links import channel_link, playlist_link, watch_link
from .providers import listing_options, metadata, youtube_js
from .sources import NICO_ID, VIDEO_ID, YOUTUBE_ID
from .storage import video_folder
from .youniverse import seeded_listing

playlists = Blueprint("playlists", __name__)
YT_LIST = re.compile(r"[A-Za-z0-9_-]{1,128}")
NV_LIST = re.compile(r"[0-9]{1,18}")
LOCAL_LIST = re.compile(r"local-[0-9a-f]{32}")
CREATOR_ID = re.compile(rf"(?:{CHANNEL_ID.pattern}|@[\w.·-]{{1,100}}|nv:(?:ch)?[0-9]{{1,18}})")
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
        uid = (channel_id or text(raw.get("uploader_id")) or "").removeprefix("nv:")
        channel_id = "nv:" + uid if re.fullmatch(r"(?:ch)?[0-9]{1,18}", uid) else None
    elif not CHANNEL_ID.fullmatch(channel_id or ""):
        channel_id = None
    if channel_id:
        channel = channel or channel_id
        db.execute("INSERT OR IGNORE INTO channels (id, name) VALUES (?, ?)", (channel_id, channel))
    db.execute("""
        INSERT INTO videos (id, title, channel, channel_id, uploader_id, channel_is_verified, topic, duration, view_count,
                            timestamp, upload_date, description)
        VALUES (:id, :title, :channel, :channel_id, :uploader_id, :channel_is_verified, :topic, :duration, :view_count,
                :timestamp, :upload_date, :description)
        ON CONFLICT(id) DO UPDATE SET title = coalesce(excluded.title, title),
            channel = coalesce(excluded.channel, channel), channel_id = coalesce(channel_id, excluded.channel_id),
            channel_is_verified = coalesce(excluded.channel_is_verified, channel_is_verified),
            uploader_id = coalesce(excluded.uploader_id, uploader_id), topic = coalesce(excluded.topic, topic),
            duration = coalesce(excluded.duration, duration), view_count = coalesce(excluded.view_count, view_count),
            timestamp = coalesce(excluded.timestamp, timestamp), upload_date = coalesce(excluded.upload_date, upload_date),
            description = coalesce(excluded.description, description)
        WHERE NOT has_info
    """, {**summary(raw), "id": key, "channel": channel, "channel_id": channel_id,
          "description": text(raw.get("description"))})
    save_listing_details(db, key, raw)


def replace_items(db, key, items):
    previous = defaultdict(deque)
    for row in db.execute("SELECT id, video_id FROM playlist_items WHERE playlist_id = ? ORDER BY position", (key,)):
        previous[row["video_id"]].append(row["id"])
    for position, (video_id, raw) in enumerate(items):
        save_listing(db, video_id, raw)
        video_id = canonical_id(db, video_id)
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
    entries = dict(items)
    pending = [row[0] for row in database().execute("""
        SELECT DISTINCT p.video_id FROM playlist_items p JOIN videos v ON v.id = p.video_id
        WHERE p.playlist_id = ? AND v.thumbnail IS NULL AND NOT EXISTS
            (SELECT 1 FROM thumbnails WHERE id = p.video_id)
    """, (key,)) if row[0] in entries] if items else []
    return {"id": key, "missing": cache_images(pending, entries) if pending else 0}


def get_playlist(key):
    return database().execute("SELECT * FROM playlists WHERE id = ?", (key,)).fetchone()


def playlist_items(key):
    rows = database().execute("""
        SELECT c.*, v.is_short, p.id AS entry_id FROM playlist_items p JOIN video_cards c ON c.id = p.video_id
        JOIN videos v ON v.id = c.id
        WHERE p.playlist_id = ? AND (? OR c.original IS NOT NULL) ORDER BY p.position
    """, (key, "download" in g.permissions))
    items = []
    for row in rows:
        item = card(row)
        item["entry_id"] = row["entry_id"]
        item["url"] = watch_link(row["id"], list=key, entry=row["entry_id"])
        items.append(item)
    return items


def playback(key, video_id):
    if not key or not (playlist := get_playlist(key)):
        return None
    items = sort_entries(playlist_items(key), order_for(key, g.user["id"]) or order_for(key, 0))
    entry = request.args.get("entry", type=int)
    for i, item in enumerate(items):
        if item["id"] == video_id and (entry is None or entry == item["entry_id"]):
            return {"title": playlist["title"], "url": playlist_link(key),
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
    return [dict(row) | {"cover": video_thumbnail(row["cover_id"], row)} for row in rows]


def creator_link(playlist):
    key = playlist["creator_id"] or ""
    if playlist["source"] == "nv" and not key.startswith("nv:"):
        key = "nv:" + key
    if CREATOR_ID.fullmatch(key):
        return channel_link(key)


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
    manage = g.admin or can_edit(playlist)
    shared = manage and request.args.get("order") == "shared"
    default = order_for(key, 0)
    personal = order_for(key, g.user["id"])
    preference = default if shared else personal
    mode = preference["mode"] if preference else ("source" if shared else "inherit")
    shared_items = sort_entries(items, default)
    playback_items = sort_entries(items, personal) if personal else shared_items
    data = {"videos": shared_items if shared else playback_items,
            "source_order": [item["entry_id"] for item in items],
            "shared_order": [item["entry_id"] for item in shared_items]}
    return render_template("playlist.html", key=key, playlist=playlist, origin=ORIGINS[playlist["source"]],
                           cover=items[0]["thumbnail"] if items else "", mode=mode, shared=shared,
                           manage=manage, editable=can_edit(playlist), creator_link=creator_link(playlist),
                           data=data, playback_items=playback_items)


@playlists.post("/playlist/<key>/<action>")
def refresh(key, action):
    if "download" not in g.permissions:
        abort(403)
    return request_playlist(key, action, submit)


def request_playlist(key, action, queue):
    if action not in ("discover", "metadata", "videos"):
        abort(404)
    remote_key(key[:2], key[2:])
    existing = get_playlist(key)
    if action == "discover" and existing:
        return {"id": key, "missing": 0}
    if action != "discover" and not existing:
        abort(404)
    return queue("playlist", key=key, action=action)


def can_edit(playlist):
    return playlist["source"] == "local" and (g.admin or playlist["owner_id"] == g.user["id"])


def order_for(key, viewer):
    return database().execute("""
        SELECT mode, sequence FROM playlist_orders WHERE playlist_id = ? AND viewer = ?
    """, (key, viewer)).fetchone()


@playlists.post("/playlists/<key>/order")
def order(key):
    return save_order(key, request.get_json())


def save_order(key, payload):
    if not isinstance(payload, dict) or payload.get("scope") not in ("mine", "shared"):
        abort(400)
    shared = payload["scope"] == "shared"
    viewer = 0 if shared else g.user["id"]
    mode = payload.get("mode")
    if mode not in ("inherit", "source", "latest", "oldest", "popular", "custom") or (shared and mode == "inherit"):
        abort(400)
    with transaction() as db:
        playlist = get_playlist(key)
        if not playlist:
            abort(404)
        if shared and not (g.admin or can_edit(playlist)):
            abort(403)
        if playlist["revision"] != payload.get("revision"):
            return {"error": "This playlist changed. Reload before saving the order."}, 409
        sequence = []
        if mode == "custom":
            sequence = payload.get("entries")
            visible = {item["entry_id"] for item in playlist_items(key)}
            if (not isinstance(sequence, list) or any(type(i) is not int for i in sequence)
                    or len(sequence) != len(visible) or set(sequence) != visible):
                abort(400)
        if mode == "inherit" or shared and mode == "source":
            db.execute("DELETE FROM playlist_orders WHERE playlist_id = ? AND viewer = ?", (key, viewer))
        else:
            db.execute("INSERT OR REPLACE INTO playlist_orders VALUES (?, ?, ?, ?)",
                       (key, viewer, mode, json.dumps(sequence)))
        if shared:
            db.execute("UPDATE playlists SET revision = revision + 1 WHERE id = ?", (key,))
    return "", 204


def fields(values, current=None):
    def optional(name):
        value = values.get(name)
        if value is None and current:
            return current[name]
        return (value or "").strip() or None

    title = values.get("title", current["title"] if current else "").strip()
    description = optional("description") or ""
    creator = optional("creator") or g.user["username"]
    if not 1 <= len(title) <= 150 or len(description) > 5000 or len(creator) > 100:
        raise FormError("Use a title up to 150 characters, a creator up to 100 and a description up to 5,000.")
    creator_id = optional("creator_id")
    if creator_id and not CREATOR_ID.fullmatch(creator_id):
        raise FormError("Enter a YouTube channel ID, @handle or Nico ID such as nv:123.")
    views = optional("view_count")
    if views is not None:
        if not re.fullmatch(r"[0-9]{1,19}", str(views)) or int(views) >= 2**63:
            raise FormError("Enter a whole number of views between 0 and 9,223,372,036,854,775,807.")
        views = int(views)
    return title, description, creator, creator_id, views


def save_suggestion(db, video_id):
    row = related_listing(db, video_id)
    if not row:
        listing = seeded_listing(video_id)
        if not listing:
            raise FormError("Choose a video from your library.")
        save_listing(db, video_id, listing)
        return
    listing = dict(row) | json.loads(row["details"] or "{}")
    if row["channel_is_verified"] is not None:
        listing["channel_is_verified"] = bool(row["channel_is_verified"])
    save_listing(db, video_id, listing)
    if row["thumbnail"]:
        # Keep the local cover even if the source's suggestions change later.
        try:
            root = video_folder(row["video_id"]).parent
            path = public_asset(root, row["video_id"], row["thumbnail"])
            if path and 0 < path.stat().st_size <= MAX_IMAGE:
                save_images(db, [(video_id, "image/jpeg", path.read_bytes())])
        except (OSError, ValueError):
            pass


def add_entry(db, key, video_id):
    video_id = canonical_id(db, video_id)
    if not VIDEO_ID.fullmatch(video_id):
        raise FormError("Choose a video from your library.")
    if not db.execute("""
        SELECT 1 FROM videos WHERE id = ? AND (original IS NOT NULL OR ?)
    """, (video_id, "download" in g.permissions)).fetchone():
        if "download" not in g.permissions:
            raise FormError("Choose a video from your library.")
        save_suggestion(db, video_id)
    return db.execute("""
        INSERT INTO playlist_items (playlist_id, video_id, position)
        SELECT ?, ?, coalesce(max(position), -1) + 1 FROM playlist_items WHERE playlist_id = ?
    """, (key, video_id, key)).lastrowid


@playlists.get("/playlists/mine")
def mine():
    return {"playlists": [dict(row) for row in database().execute("""
        SELECT id, title FROM playlists WHERE owner_id = ? ORDER BY title COLLATE NOCASE
    """, (g.user["id"],))]}


@playlists.post("/playlists/new")
def create():
    try:
        key = create_playlist(request.form)
    except FormError as error:
        flash(str(error), "error")
        return redirect(url_for("playlists.view"))
    return redirect(url_for("playlists.view", p=key))


@playlists.post("/playlists/<key>/edit")
def edit(key):
    action = request.form.get("action")
    try:
        edit_playlist(key, action, request.form)
        if action == "delete":
            return redirect(url_for("playlists.view"))
    except FormError as error:
        if request.headers.get("X-MyTube") == "playlist":
            return {"error": str(error)}, 400
        flash(str(error), "error")
    if request.headers.get("X-MyTube") == "playlist":
        return "", 204
    return redirect(url_for("playlists.view", p=key))


def create_playlist(values):
    key = "local-" + uuid4().hex
    with transaction() as db:
        db.execute("""
            INSERT INTO playlists (id, source, owner_id, title, description, creator, creator_id, view_count)
            VALUES (?, 'local', ?, ?, ?, ?, ?, ?)
        """, (key, g.user["id"], *fields(values)))
        if video_id := values.get("video_id", "").strip():
            add_entry(db, key, video_id)
    return key


def edit_playlist(key, action, values):
    with transaction() as db:
        playlist = get_playlist(key)
        if not playlist:
            abort(404)
        if not can_edit(playlist):
            abort(403)
        if action == "metadata":
            db.execute("""
                UPDATE playlists SET title = ?, description = ?, creator = ?, creator_id = ?, view_count = ?,
                       metadata_updated = CURRENT_TIMESTAMP WHERE id = ?
            """, (*fields(values, playlist), key))
        elif action == "delete":
            db.execute("DELETE FROM playlists WHERE id = ?", (key,))
            return
        elif action in ("add", "remove"):
            entry_id = None
            if action == "add":
                entry_id = add_entry(db, key, values.get("video_id", "").strip())
            elif not db.execute("DELETE FROM playlist_items WHERE id = ? AND playlist_id = ?",
                                (values.get("entry_id"), key)).rowcount:
                abort(404)
            db.execute("""
                UPDATE playlists SET videos_updated = CURRENT_TIMESTAMP, revision = revision + 1 WHERE id = ?
            """, (key,))
            return entry_id
        else:
            abort(400)

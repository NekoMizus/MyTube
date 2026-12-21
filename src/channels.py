"""Import channel profiles and flat upload lists without opening video pages."""

from concurrent.futures import ThreadPoolExecutor
import re
from urllib.parse import unquote

from flask import Blueprint, Response, abort, current_app, g, request
import requests
from yt_dlp import YoutubeDL
from yt_dlp.utils import YoutubeDLError

from .accounts import database, transaction
from .catalog import CHANNEL_ID, flag, number, summary, text
from .prepare import VIDEO_ID

channels = Blueprint("channels", __name__)
YOUTUBE = "https://www.youtube.com/"
IMAGE_URL = re.compile(r"https://(?:i[1-4]?\.ytimg\.com|yt3\.(?:ggpht|googleusercontent)\.com)/[^\s\\]+")
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/avif"}
MAX_IMAGE = 5 * 1024 * 1024


def channel_url(value):
    """Rebuild a root channel URL. Never pass a user-supplied host or query to yt-dlp."""
    path = unquote(value.strip().split("?", 1)[0].split("#", 1)[0])
    path = re.sub(r"^(?:https?://)?(?:(?:www|m)\.)?youtube\.com/", "", path, flags=re.I)
    path = re.sub(r"/(?:videos|shorts|streams|featured|about)/?$", "", path).rstrip("/")
    channel_id = path.removeprefix("channel/")
    if CHANNEL_ID.fullmatch(channel_id):
        return YOUTUBE + "channel/" + channel_id
    if re.fullmatch(r"(?:@|c/|user/)[\w.·-]{1,100}", path) and path.split("/")[-1] not in (".", ".."):
        return YOUTUBE + path
    return None


def extract_channel(url, *, videos):
    options = {
        "quiet": True, "skip_download": True, "getcomments": False, "extract_flat": True,
        "socket_timeout": 20, "extractor_args": {"youtubetab": {"approximate_date": ["true"]}},
    }
    if not videos:
        # YoutubeTab skips the extra tab requests and YoutubeDL selects zero items.
        options["playlist_items"] = "0"
    with YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False, ie_key="YoutubeTab")


def uploads(playlist):
    # A root channel may contain another playlist for each of Videos, Live and Shorts.
    entries = playlist.get("entries")
    if not isinstance(entries, (list, tuple)):
        raise ValueError("Missing channel entries")
    valid = False
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Incomplete channel entries")
        if "entries" in entry or entry.get("_type") == "playlist":
            yield from uploads(entry)
            valid = True
        elif VIDEO_ID.fullmatch(text(entry.get("id")) or ""):
            yield entry
            valid = True
    if entries and not valid:
        raise ValueError("Invalid channel entries")


def image_url(info, *, avatar=False):
    choices = []
    for item in info.get("thumbnails") or []:
        if not isinstance(item, dict):
            continue
        url = text(item.get("url")) or ""
        if not IMAGE_URL.fullmatch(url):
            continue
        if avatar:
            if item.get("id") == "avatar_uncropped":
                return url
            if item.get("id") == "banner_uncropped" or (item.get("preference") or 0) < 0:
                continue
        choices.append((number(item.get("width")) or 0, url))
    if choices:
        return max(choices)[1]
    fallback = text(info.get("thumbnail")) or ""
    if IMAGE_URL.fullmatch(fallback) and not (avatar and info.get("thumbnails")):
        return fallback
    if not avatar:
        return f"https://i.ytimg.com/vi/{info['id']}/hqdefault.jpg"
    return None


def fetch_image(url):
    if not url:
        return None
    try:
        with requests.get(url, stream=True, timeout=(5, 15), allow_redirects=False) as response:
            mime = response.headers.get("Content-Type", "").partition(";")[0].lower()
            if response.status_code != 200 or mime not in IMAGE_TYPES:
                return None
            image = bytearray()
            for chunk in response.iter_content(65536):
                image.extend(chunk)
                if len(image) > MAX_IMAGE:
                    return None
            if image:
                return mime, bytes(image)
    except requests.RequestException:
        return None


def save_images(db, images):
    db.executemany("INSERT OR REPLACE INTO thumbnails VALUES (?, ?, ?)", images)


def cache_thumbnails(channel_id, entries):
    # Do not hold a database transaction during network requests or buffer a whole channel.
    pending = [row[0] for row in database().execute("""
        SELECT id FROM videos v WHERE channel_id = ? AND list_position IS NOT NULL
            AND thumbnail IS NULL AND NOT EXISTS (SELECT 1 FROM thumbnails WHERE id = v.id)
        ORDER BY list_position
    """, (channel_id,)) if row[0] in entries]
    missing = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(pending), 24):
            batch = pending[start:start + 24]
            results = pool.map(fetch_image, (image_url(entries[key]) for key in batch))
            images = [(key, *image) for key, image in zip(batch, results) if image]
            missing += len(batch) - len(images)
            with database() as db:
                save_images(db, images)
    return missing


def save_profile(db, key, info, avatar):
    name = text(info.get("channel")) or text(info.get("uploader")) or text(info.get("title"))
    if not name:
        raise ValueError("Missing channel name")
    db.execute("""
        INSERT INTO channels (id, name, handle, description, subscribers, verified, metadata_updated)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(id) DO UPDATE SET name = excluded.name, handle = coalesce(excluded.handle, handle),
            description = coalesce(excluded.description, description),
            subscribers = coalesce(excluded.subscribers, subscribers),
            verified = coalesce(excluded.verified, verified), metadata_updated = excluded.metadata_updated
    """, (key, name, text(info.get("uploader_id")), text(info.get("description")),
          number(info.get("channel_follower_count")), flag(info.get("channel_is_verified"))))
    if avatar:
        save_images(db, [(key, *avatar)])


def save_uploads(db, key, entries):
    db.execute("UPDATE videos SET list_position = NULL WHERE channel_id = ?", (key,))
    for position, (video_id, raw) in enumerate(entries.items()):
        # A listing has approximate dates and sometimes abbreviated titles. Keep full watch metadata.
        db.execute("""
            INSERT INTO videos (id, channel_id, list_position, title, topic, duration, view_count,
                                timestamp, upload_date, description)
            VALUES (:id, :channel_id, :position, :title, :topic, :duration, :view_count,
                    :timestamp, :upload_date, :description)
            ON CONFLICT(id) DO UPDATE SET channel_id = excluded.channel_id,
                list_position = excluded.list_position,
                title = CASE WHEN has_info THEN title ELSE excluded.title END,
                topic = CASE WHEN has_info THEN topic ELSE excluded.topic END,
                duration = CASE WHEN has_info THEN duration ELSE excluded.duration END,
                view_count = CASE WHEN has_info THEN view_count ELSE excluded.view_count END,
                timestamp = CASE WHEN has_info THEN timestamp ELSE excluded.timestamp END,
                upload_date = CASE WHEN has_info THEN upload_date ELSE excluded.upload_date END,
                description = CASE WHEN has_info THEN description ELSE excluded.description END
            WHERE channel_id IS NULL OR channel_id = excluded.channel_id
        """, {**summary(raw), "id": video_id, "channel_id": key, "position": position,
              "description": text(raw.get("description"))})
    # Unlisted or deleted uploads disappear from the list, but never remove a local copy.
    db.execute("""
        DELETE FROM thumbnails WHERE id IN (
            SELECT id FROM videos WHERE channel_id = ? AND list_position IS NULL
                AND NOT has_info AND original IS NULL
        )
    """, (key,))
    db.execute("""
        DELETE FROM videos WHERE channel_id = ? AND list_position IS NULL
            AND NOT has_info AND original IS NULL AND id NOT IN (SELECT video_id FROM imports)
    """, (key,))
    db.execute("UPDATE channels SET videos_updated = CURRENT_TIMESTAMP WHERE id = ?", (key,))


def refresh(url, action, expected_id):
    info = extract_channel(url, videos=action != "metadata")
    if not isinstance(info, dict):
        raise ValueError("Missing channel")
    key = text(info.get("channel_id")) or text(info.get("id")) or ""
    if not CHANNEL_ID.fullmatch(key) or (expected_id and expected_id != key):
        raise ValueError("Unexpected channel")
    entries = {} if action == "metadata" else {v["id"]: v for v in uploads(info)}
    avatar = fetch_image(image_url(info, avatar=True)) if action != "videos" else None
    with transaction() as db:
        if action != "videos":
            save_profile(db, key, info, avatar)
        if action != "metadata":
            save_uploads(db, key, entries)
    missing = cache_thumbnails(key, entries) if entries else 0
    return {"channel_id": key, "missing": missing + int(action != "videos" and not avatar)}


@channels.post("/channels")
@channels.post("/channels/<channel_id>/<action>")
def update(channel_id=None, action="add"):
    if "download" not in g.permissions:
        abort(403)
    if channel_id is None:
        url = channel_url(request.form.get("channel", ""))
        if not url:
            return {"error": "Enter a YouTube channel URL, @handle or channel ID."}, 400
        if url.startswith(YOUTUBE + "channel/"):
            channel_id = url.rsplit("/", 1)[1]
    else:
        if action not in ("metadata", "videos") or not database().execute(
                "SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone():
            abort(404)
        url = channel_url(channel_id)
    lock = current_app.extensions["channel_lock"]
    if not lock.acquire(blocking=False):
        return {"error": "A channel is already updating. Try again when it finishes."}, 409
    try:
        return refresh(url, action, channel_id)
    except (YoutubeDLError, OSError, ValueError) as error:
        current_app.logger.warning("Channel update failed (%s)", type(error).__name__)
        return {"error": "Couldn’t load this channel. Check the address and try again."}, 502
    finally:
        lock.release()


@channels.get("/thumbnails/<key>")
def thumbnail(key):
    if "download" not in g.permissions and not database().execute("""
        SELECT 1 FROM videos WHERE (channel_id = ? OR id = ?) AND original IS NOT NULL
    """, (key, key)).fetchone():
        abort(404)
    row = database().execute("SELECT image, mime FROM thumbnails WHERE id = ?", (key,)).fetchone()
    if row is None:
        abort(404)
    return Response(row["image"], mimetype=row["mime"])

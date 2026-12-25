"""Import channel profiles and flat upload lists without opening video pages."""

from concurrent.futures import ThreadPoolExecutor
import re
from urllib.parse import unquote

from flask import Response, abort, g
import requests
from yt_dlp import YoutubeDL

from .accounts import FormError, database, transaction
from .catalog import CHANNEL_ID, flag, number, save_listing_details, summary, text
from . import nico_channels
from .jobs import report_progress
from .providers import listing_options, metadata, youtube_js
from .sources import YOUTUBE_ID

YOUTUBE = "https://www.youtube.com/"
IMAGE_URL = re.compile(
    r"https://(?:i[1-4]?\.ytimg\.com|yt3\.(?:ggpht|googleusercontent)\.com|"
    r"(?:img\.nicoprofile|img\.cdn|nicovideo\.cdn|secure-dcdn(?:\.cdn)?|secure-d|res)\.nimg\.jp)/[^\s\\]+"
)
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/avif"}
MAX_IMAGE = 5 * 1024 * 1024


def channel_url(value):
    """Rebuild a root channel URL. Never pass a user-supplied host or query to yt-dlp."""
    path = unquote(value.strip().split("?", 1)[0].split("#", 1)[0])
    if nico := nico_channels.creator_url(path):
        return nico
    path = re.sub(r"^(?:https?://)?(?:(?:www|m)\.)?youtube\.com/", "", path, flags=re.I)
    path = re.sub(r"/(?:videos|shorts|streams|featured|playlists|about)/?$", "", path).rstrip("/")
    channel_id = path.removeprefix("channel/")
    if CHANNEL_ID.fullmatch(channel_id):
        return YOUTUBE + "channel/" + channel_id
    if re.fullmatch(r"(?:@|c/|user/)[\w.·-]{1,100}", path) and path.split("/")[-1] not in (".", ".."):
        return YOUTUBE + path
    return None


def extract_channel(url, *, videos):
    options = listing_options("shorts" if url.endswith("/shorts") else "channel", videos=videos)
    with YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False, ie_key="YoutubeTab")


def uploads(playlist, shorts=False):
    # A root channel may contain another playlist for each of Videos, Live and Shorts.
    entries = playlist.get("entries")
    if not isinstance(entries, (list, tuple)):
        raise ValueError("Missing channel entries")
    valid = False
    shorts = shorts or any((text(playlist.get(k)) or "").rstrip("/").endswith("/shorts")
                           for k in ("url", "webpage_url", "original_url"))
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Incomplete channel entries")
        if "entries" in entry or entry.get("_type") == "playlist":
            yield from uploads(entry, shorts)
            valid = True
        elif YOUTUBE_ID.fullmatch(text(entry.get("id")) or ""):
            yield {**entry, "is_short": True} if shorts else entry
            valid = True
    if entries and not valid:
        raise ValueError("Invalid channel entries")


def image_url(info, *, avatar=False, banner=False):
    choices = []
    for item in info.get("thumbnails") or []:
        if not isinstance(item, dict):
            continue
        url = text(item.get("url")) or ""
        if not IMAGE_URL.fullmatch(url):
            continue
        if banner:
            if item.get("id") == "banner_uncropped":
                return url
            if (item.get("preference") or 0) >= 0:
                continue
        if avatar:
            if item.get("id") == "avatar_uncropped":
                return url
            if item.get("id") == "banner_uncropped" or (item.get("preference") or 0) < 0:
                continue
        choices.append((number(item.get("width")) or 0, url))
    if choices:
        return max(choices)[1]
    if banner:
        return None
    # The Nico flat playlist extractor supplies ordered image URLs in thumbnail.
    fallback = info.get("thumbnail")
    if not (avatar and info.get("thumbnails")):
        for url in fallback if isinstance(fallback, list) else [fallback]:
            if isinstance(url, str) and IMAGE_URL.fullmatch(url):
                return url
    if not avatar and YOUTUBE_ID.fullmatch(text(info.get("id")) or ""):
        return f"https://i.ytimg.com/vi/{info['id']}/hqdefault.jpg"
    return None


def fetch_image(url):
    if not url or not IMAGE_URL.fullmatch(url):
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
    return cache_images(pending, entries)


def cache_images(pending, entries):
    missing = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(pending), 24):
            report_progress("Saving thumbnails", completed=start, total=len(pending))
            batch = pending[start:start + 24]
            results = pool.map(fetch_image, (image_url(entries[key]) for key in batch))
            images = []
            for index, (key, image) in enumerate(zip(batch, results), start + 1):
                if image:
                    images.append((key, *image))
                report_progress("Saving thumbnails", completed=index, total=len(pending))
            missing += len(batch) - len(images)
            with database() as db:
                save_images(db, images)
    return missing


def save_profile(db, key, info, avatar, banner):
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
    if banner:
        save_images(db, [("banner:" + key, *banner)])


def record_uploads(db, key, *, complete=True):
    """Remember each listed video once, in order from oldest to newest."""
    db.execute("""
        INSERT INTO upload_events (channel_id, video_id)
        SELECT channel_id, id FROM videos v
        WHERE channel_id = ? AND list_position IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM upload_events e WHERE e.channel_id = v.channel_id AND e.video_id = v.id
        )
        ORDER BY list_position DESC
    """, (key,))
    # Only a full channel check can establish a new subscriber's starting point.
    if not complete:
        return
    db.execute("""
        UPDATE channel_bells SET since = (SELECT coalesce(max(id), 0) FROM upload_events)
        WHERE channel_id = ? AND since IS NULL
    """, (key,))


def save_uploads(db, key, entries, *, shorts_only=False):
    if not shorts_only:
        db.execute("UPDATE videos SET list_position = NULL WHERE channel_id = ?", (key,))
    count = 0
    for position, (video_id, raw) in enumerate(entries.items()):
        # A listing has approximate dates and sometimes abbreviated titles. Keep full watch metadata.
        saved = db.execute("""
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
        if saved.rowcount:
            save_listing_details(db, video_id, raw)
            count += 1
    if not shorts_only:
        finish_upload_list(db, key)
    if db.execute("SELECT 1 FROM channel_bells WHERE channel_id = ?", (key,)).fetchone():
        record_uploads(db, key, complete=not shorts_only)
    return count


def finish_upload_list(db, key):
    """Only a full refresh can remove absent listings and reset the daily check."""
    # A merged upload still supplies the thumbnail and metadata for its tab.
    unlisted = """
        channel_id = ? AND list_position IS NULL AND NOT has_info AND original IS NULL
        AND NOT EXISTS (SELECT 1 FROM playlist_items WHERE video_id = videos.id)
        AND id NOT IN (SELECT source_id FROM video_merges)
        AND id NOT IN (SELECT kept_id FROM video_merges)
    """
    db.execute(f"DELETE FROM thumbnails WHERE id IN (SELECT id FROM videos WHERE {unlisted})", (key,))
    db.execute(f"DELETE FROM videos WHERE {unlisted} AND id NOT IN (SELECT video_id FROM imports)", (key,))
    db.execute("UPDATE channels SET videos_updated = CURRENT_TIMESTAMP WHERE id = ?", (key,))


def channel_data(info, action, expected_id):
    if not isinstance(info, dict):
        raise ValueError("Missing channel")
    key = text(info.get("channel_id")) or text(info.get("id")) or ""
    if not CHANNEL_ID.fullmatch(key) or (expected_id and expected_id != key):
        raise ValueError("Unexpected channel")
    if action not in ("videos", "shorts") and not any(text(info.get(k)) for k in ("channel", "uploader", "title")):
        raise ValueError("Missing channel name")
    entries = {} if action == "metadata" else {v["id"]: v for v in uploads(info, shorts=action == "shorts")}
    return key, info, entries


def cached_profile(url, expected_id):
    handle = url.rsplit("/", 1)[-1] if not expected_id and url.startswith(YOUTUBE + "@") else None
    row = database().execute("""
        SELECT id FROM channels WHERE (id = ? OR handle = ?) AND metadata_updated IS NOT NULL
    """, (expected_id, handle)).fetchone()
    if row:
        return {"channel_id": row["id"], "missing": 0}


def refresh(url, action, expected_id):
    if action == "discover":
        if cached := cached_profile(url, expected_id):
            return cached
        action = "metadata"
    report_progress({"videos": "Fetching uploads", "shorts": "Fetching Shorts",
                     "metadata": "Fetching channel details"}.get(action, "Fetching channel and uploads"))
    shorts_only = action == "shorts"
    if url.startswith(YOUTUBE):
        tab_url = url + "/shorts" if shorts_only else url
        key, info, entries = metadata(
            lambda: channel_data(extract_channel(tab_url, videos=action != "metadata"), action, expected_id),
            lambda: channel_data(youtube_js("channel", url, action), action, expected_id),
        )
    else:
        key, info, entries = nico_channels.channel_data(url, action)
        if expected_id and key != expected_id:
            raise ValueError("Unexpected channel")
    avatar = banner = None
    update_profile = action != "videos" and not (shorts_only and cached_profile(url, key))
    if update_profile:
        report_progress("Fetching channel artwork")
        avatar = fetch_image(image_url(info, avatar=True))
        if banner_url := image_url(info, banner=True):
            banner = fetch_image(banner_url)
    report_progress("Saving channel")
    with transaction() as db:
        if update_profile:
            save_profile(db, key, info, avatar, banner)
        if action != "metadata":
            count = save_uploads(db, key, entries, shorts_only=shorts_only)
    missing = cache_thumbnails(key, entries) if entries else 0
    result = {"channel_id": key, "missing": missing + int(update_profile and not avatar)}
    if shorts_only:
        result["shorts"] = count
    return result


def request_channel(channel_id, action, value, queue):
    if channel_id is None:
        url = channel_url(value)
        if action == "shorts" and not (url and url.startswith(YOUTUBE)):
            raise FormError("Enter a YouTube channel URL, @handle or channel ID.")
        if not url:
            raise FormError("Enter a YouTube or Nico creator URL, @handle or channel ID.")
        if url.startswith(YOUTUBE + "channel/"):
            channel_id = url.rsplit("/", 1)[1]
        elif url.startswith(nico_channels.NICO):
            channel_id = "nv:" + url.rsplit("/", 1)[1]
        elif url.startswith(nico_channels.CHANNEL) and re.fullmatch(r"ch[0-9]+", url.split("/")[-2]):
            channel_id = "nv:" + url.split("/")[-2]
    else:
        if action == "playlists" and not (CHANNEL_ID.fullmatch(channel_id)
                                          or re.fullmatch(r"nv:[0-9]{1,18}", channel_id)):
            abort(404)
        if action == "shorts" and not CHANNEL_ID.fullmatch(channel_id):
            abort(404)
        if action not in ("metadata", "videos", "shorts", "playlists") or not database().execute(
                "SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone():
            abort(404)
        url = channel_url(channel_id)
    if not url:
        abort(404)
    if action == "discover" and (cached := cached_profile(url, channel_id)):
        return cached
    kind = {"shorts": "shorts", "playlists": "channel_playlists"}.get(action, "channel")
    return queue(kind, url=url, action=action, expected_id=channel_id)


def cached_artwork(key):
    if "download" not in g.permissions and not database().execute("""
        SELECT 1 FROM videos WHERE original IS NOT NULL AND
            (id = :key OR channel_id = :channel OR channel_id IN (
                SELECT source_id FROM channel_merges WHERE kept_id = :channel))
    """, {"channel": key.removeprefix("banner:"), "key": key}).fetchone():
        abort(404)
    row = database().execute("SELECT image, mime FROM thumbnails WHERE id = ?", (key,)).fetchone()
    if row is None:
        abort(404)
    return Response(row["image"], mimetype=row["mime"])

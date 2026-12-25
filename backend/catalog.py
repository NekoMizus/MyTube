"""Import local yt-dlp snapshots and playback files into SQLite."""

from datetime import datetime, timezone
import json
import math
import re

from .accounts import database, transaction
from .prepare import VIDEO_TYPES, original
from .sources import SHORT_URL, VIDEO_ID, folder_key, folder_name
from .timed_comments import playback_time, read_chat

CHANNEL_ID = re.compile(r"UC[a-zA-Z0-9_-]{22}")
IMAGE_TYPES = ("webp", "jpg", "png", "jpeg", "avif")
QUALITY = re.compile(r"(\d{2,4})p\.(?:webm|mp4)")
CAPTIONS = re.compile(r"(dub\.)?([a-zA-Z0-9_-]{2,32})\.vtt")
AUDIO = re.compile(r"dub\.([a-zA-Z0-9_-]{2,32})\.(?:opus|m4a|mp3|ogg|webm)")
TEXT_FIELDS = ("title", "channel", "uploader_id", "upload_date", "topic")
NUMBER_FIELDS = ("duration", "view_count", "timestamp")
SUMMARY = TEXT_FIELDS + NUMBER_FIELDS + ("channel_is_verified",)
COMMENT_TEXT = ("id", "parent", "author", "text", "_time_text")
COMMENT_FLAGS = ("author_is_uploader", "is_favorited", "is_pinned", "author_is_verified")


def public_asset(root, video_id, filename):
    if not VIDEO_ID.fullmatch(video_id):
        return None
    folder = root / folder_name(video_id)
    path = folder / filename
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    if re.fullmatch(r"channel\.jpg|related-[\w-]{11}\.jpg", filename):
        return path
    if filename.startswith(folder.name + "."):
        suffix = filename[len(folder.name) + 1:]
        if (suffix in VIDEO_TYPES + IMAGE_TYPES + ("poster.webp", "previews.jpg")
                or QUALITY.fullmatch(suffix) or CAPTIONS.fullmatch(suffix)
                or AUDIO.fullmatch(suffix)):
            return path
    return None


def read_json(path, expected):
    if path.is_symlink() or not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError, RecursionError):
        return None
    return value if isinstance(value, expected) else None


def text(value):
    return value if isinstance(value, str) else None


def number(value):
    if type(value) in (int, float) and 0 <= value < 2**63 and math.isfinite(value):
        return value
    return None


def flag(value):
    return value if isinstance(value, bool) else None


def is_short(raw, video_id):
    if video_id.startswith("nv:"):
        return False
    if isinstance(raw.get("is_short"), bool):
        return raw["is_short"]
    for field in ("url", "original_url", "webpage_url"):
        match = SHORT_URL.fullmatch(text(raw.get(field)) or "")
        if match and match[1] == video_id:
            return True
    width, height, duration = (number(raw.get(key)) for key in ("width", "height", "duration"))
    if duration and duration > 180:
        return False
    return bool((duration and width and height and width <= height)
                or re.search(r"(?i)(?:^|\s)#shorts?\b", text(raw.get("title")) or ""))


def summary(raw):
    item = {key: text(raw.get(key)) for key in TEXT_FIELDS}
    item.update({key: number(raw.get(key)) for key in NUMBER_FIELDS})
    item["channel_is_verified"] = flag(raw.get("channel_is_verified"))
    categories = raw.get("categories") or raw.get("genres")
    if not item["topic"] and isinstance(categories, list) and categories:
        item["topic"] = text(categories[0])
    if item["timestamp"] is None and item["upload_date"]:
        try:
            date = datetime.strptime(item["upload_date"], "%Y%m%d")
            item["timestamp"] = int(date.replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            pass
    return item


def video_info(folder):
    raw = read_json(folder / (folder.name + ".info.json"), dict)
    return normalize_info(raw, folder_key(folder))


def normalize_info(raw, video_id):
    """Keep only display and ranking fields, never source URLs, cookies or formats."""
    if not raw:
        return {}
    info = summary(raw)
    for key in ("description", "language", "channel_id"):
        info[key] = text(raw.get(key))
    for key in ("channel_follower_count", "like_count", "fps", "height", "comment_count"):
        info[key] = number(raw.get(key))
    if video_id.startswith("nv:") and re.fullmatch(r"(?:ch)?[0-9]{1,18}", info["channel_id"] or ""):
        info["channel_id"] = "nv:" + info["channel_id"]
    elif not CHANNEL_ID.fullmatch(info["channel_id"] or ""):
        info["channel_id"] = None
    if not any(value is not None for value in info.values()):
        return {}
    info["is_short"] = is_short(raw, video_id)
    tags = raw.get("tags")
    if isinstance(tags, list):
        info["tags"] = [tag for tag in tags if text(tag)]
    if isinstance(raw.get("chapters"), list):
        info["chapters"] = [dict(title=text(row.get("title")), start_time=number(row.get("start_time")),
                                 end_time=number(row.get("end_time")))
                            for row in raw["chapters"] if isinstance(row, dict)]
    if isinstance(raw.get("related"), list):
        info["related"] = raw["related"]
    if isinstance(raw.get("comments"), list):
        info["comments"] = raw["comments"]
    return info


def snapshot(db, video_id):
    row = db.execute("""
        SELECT title, channel, channel_id, uploader_id, channel_is_verified, channel_follower_count,
               upload_date, topic, duration, view_count, timestamp, description, like_count, fps,
               height, language, tags, comment_count
        FROM videos LEFT JOIN video_details ON video_id = id WHERE id = ? AND has_info
    """, (video_id,)).fetchone()
    if not row:
        return
    fields = dict(row)
    fields["tags"] = json.loads(fields["tags"] or "[]")
    fields["chapters"] = [dict(r) for r in db.execute("""
        SELECT title, start_time, end_time FROM chapters WHERE video_id = ? ORDER BY position
    """, (video_id,))]
    value = json.dumps(fields, sort_keys=True, ensure_ascii=False)
    previous = db.execute("""
        SELECT snapshot FROM metadata_history WHERE video_id = ? ORDER BY id DESC LIMIT 1
    """, (video_id,)).fetchone()
    if not previous or previous["snapshot"] != value:
        db.execute("INSERT INTO metadata_history (video_id, snapshot) VALUES (?, ?)", (video_id, value))


def save_info(db, video_id, info):
    # Capture the prior state even for libraries created before version history.
    snapshot(db, video_id)
    if info["channel_id"]:
        db.execute("""
            INSERT OR IGNORE INTO channels (id, name, handle, subscribers, verified)
            VALUES (:channel_id, coalesce(:channel, :uploader_id, :channel_id), :uploader_id,
                    :channel_follower_count, :channel_is_verified)
        """, info)
    # A fallback provider or partial refresh may not supply every field.
    fields = (*SUMMARY, "channel_id", "channel_follower_count", "description", "like_count", "fps", "height", "language")
    assignments = ", ".join(f"{key} = coalesce(:{key}, {key})" for key in fields)
    db.execute(f"UPDATE videos SET has_info = 1, {assignments} WHERE id = :id", {**info, "id": video_id})
    # A full watch response can omit the Shorts tab marker from a flat listing.
    db.execute("UPDATE videos SET is_short = max(coalesce(is_short, 0), ?) WHERE id = ?",
               (info.get("is_short", False), video_id))
    tags = json.dumps(info["tags"], ensure_ascii=False) if "tags" in info else None
    db.execute("""
        INSERT INTO video_details (video_id, tags, comment_count) VALUES (:id, coalesce(:tags, '[]'), :count)
        ON CONFLICT(video_id) DO UPDATE SET tags = coalesce(:tags, tags), comment_count = coalesce(:count, comment_count)
    """, {"id": video_id, "tags": tags, "count": info.get("comment_count")})


def save_chapters(db, video_id, chapters):
    db.execute("DELETE FROM chapters WHERE video_id = ?", (video_id,))
    for pos, row in enumerate(chapters):
        if not isinstance(row, dict):
            continue
        title, start = text(row.get("title")), number(row.get("start_time"))
        if title and start is not None:
            db.execute("INSERT INTO chapters VALUES (?, ?, ?, ?, ?)",
                       (video_id, pos, title, start, number(row.get("end_time"))))


def nico_comments(rows):
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        if "body" not in row:
            yield row  # Already normalized by a previous download.
            continue
        try:
            timestamp = int(datetime.fromisoformat(row["postedAt"].replace("Z", "+00:00")).timestamp())
        except (KeyError, ValueError, AttributeError, OverflowError, OSError):
            timestamp = None
        yield {"id": str(row["id"]), "text": text(row.get("body")), "author": text(row.get("userId")),
               "like_count": number(row.get("nicoruCount")), "timestamp": timestamp,
               "playback_time": playback_time(row)}


def save_comments(db, video_id, comments, *, mode="replace"):
    # Manual sidecars replace the list. Explicit updates refresh matching IDs
    # and append new rows. Incidental metadata can fill in missing offsets.
    existing = {}
    if mode == "replace":
        db.execute("DELETE FROM comments WHERE video_id = ?", (video_id,))
    else:
        existing = {row["id"]: row for row in db.execute(
            "SELECT id, position, playback_time FROM comments WHERE video_id = ?", (video_id,))}
    position = max((row["position"] for row in existing.values()), default=-1) + 1
    seen = set()
    if video_id.startswith("nv:"):
        comments = nico_comments(comments)
    for row in comments:
        if not isinstance(row, dict) or not text(row.get("id")) or row["id"] in seen:
            continue
        time = playback_time(row)
        if mode == "timing" and time is None:
            continue
        seen.add(row["id"])
        if row["id"] in existing:
            previous = existing[row["id"]]
            pos = previous["position"]
            if mode in ("append", "timing") or not text(row.get("text")):
                if time is not None and previous["playback_time"] is None:
                    db.execute("UPDATE comments SET playback_time = ? WHERE video_id = ? AND position = ?",
                               (time, video_id, pos))
                continue
            if time is None:
                time = previous["playback_time"]
        elif mode == "timing":
            continue
        else:
            pos = position
            position += 1
        avatar = text(row.get("author_thumbnail")) or ""
        if not avatar.startswith(("https://yt3.ggpht.com/", "https://yt3.googleusercontent.com/")):
            avatar = None
        db.execute("""
            INSERT OR REPLACE INTO comments (video_id, position, id, parent, author, text, _time_text,
                like_count, timestamp, author_is_uploader, is_favorited, is_pinned, author_is_verified, avatar, playback_time)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (video_id, pos, *(text(row.get(k)) for k in COMMENT_TEXT),
              number(row.get("like_count")), number(row.get("timestamp")),
              *(flag(row.get(k)) for k in COMMENT_FLAGS), avatar, time))


def listing_details(raw):
    values = {key: number(raw.get(key)) for key in ("like_count", "comment_count", "channel_follower_count")}
    fields = {key: value for key, value in values.items() if value is not None}
    if isinstance(raw.get("tags"), list):
        fields["tags"] = [tag for tag in raw["tags"] if text(tag)]
    return fields


def save_listing_details(db, video_id, raw):
    if is_short(raw, video_id):
        db.execute("UPDATE videos SET is_short = 1 WHERE id = ?", (video_id,))
    fields = listing_details(raw)
    if not fields:
        return
    if not db.execute("""
        UPDATE videos SET like_count = coalesce(?, like_count),
            channel_follower_count = coalesce(?, channel_follower_count)
        WHERE id = ? AND NOT has_info
    """, (fields.get("like_count"), fields.get("channel_follower_count"), video_id)).rowcount:
        return
    db.execute("""
        INSERT INTO video_details (video_id, tags, comment_count) VALUES (?, ?, ?)
        ON CONFLICT(video_id) DO UPDATE SET comment_count = coalesce(excluded.comment_count, comment_count),
            tags = CASE WHEN excluded.tags = '[]' THEN tags ELSE excluded.tags END
    """, (video_id, json.dumps(fields.get("tags", [])), fields.get("comment_count")))


def save_related(db, video_id, rows):
    db.execute("DELETE FROM related_videos WHERE video_id = ?", (video_id,))
    db.execute("DELETE FROM related_channels WHERE video_id = ?", (video_id,))
    for pos, row in enumerate(rows):
        key = text(row.get("id")) if isinstance(row, dict) else None
        if not key or not VIDEO_ID.fullmatch(key):
            continue
        channel = text(row.get("channel_id"))
        if channel:
            db.execute("INSERT INTO related_channels VALUES (?, ?, ?)", (video_id, pos, channel))
        db.execute("""
            INSERT INTO related_videos (video_id, position, id, title, channel, uploader_id,
                channel_is_verified, topic, duration, view_count, timestamp, upload_date)
            VALUES (:source, :pos, :id, :title, :channel, :uploader_id, :channel_is_verified,
                :topic, :duration, :view_count, :timestamp, :upload_date)
        """, {**summary(row), "source": video_id, "pos": pos, "id": key})
        details = listing_details(row)
        if is_short(row, key):
            details["is_short"] = True
        if details:
            db.execute("INSERT INTO related_details VALUES (?, ?, ?)", (video_id, pos, json.dumps(details)))


def modified(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def import_video(folder, extras, *, info=None, location=0, comment_update=None):
    """Only parse new or changed sidecars. Missing or invalid files cannot erase saved details."""
    video_id = folder_key(folder)
    extra = extras / video_id
    paths = {
        "folder": folder,
        "info": folder / (folder.name + ".info.json"),
        "comments": folder / (folder.name + ".comments.json"),
        "live_chat": folder / (folder.name + ".live_chat.json"),
        "chapters": extra / "chapters.json",
        "related": extra / "related.json",
    }
    stamps = {key: modified(path) if not path.is_symlink() else None for key, path in paths.items()}
    old = database().execute("""
        SELECT i.*, v.is_short FROM imports i JOIN videos v ON v.id = i.video_id WHERE video_id = ?
    """, (video_id,)).fetchone()
    changed = {key for key, stamp in stamps.items() if not old or old[key] != stamp}
    if isinstance(info, dict) or (stamps["info"] and not database().execute(
            "SELECT 1 FROM video_details WHERE video_id = ?", (video_id,)).fetchone()):
        changed.add("info")
    # Classify existing downloads once without replacing newer catalog metadata.
    if old and old["is_short"] is None and stamps["info"] and "info" not in changed:
        short = is_short(read_json(paths["info"], dict) or {}, video_id)
        with transaction() as db:
            db.execute("UPDATE videos SET is_short = ? WHERE id = ?", (short, video_id))
    if not changed and comment_update is None:
        return

    # Restore offsets once for older catalogs without replacing merged threads or metadata.
    legacy = []
    if old and old["live_chat"] == -1:
        if "comments" not in changed and stamps["comments"]:
            legacy = read_json(paths["comments"], list) or []
        if "info" not in changed and stamps["info"] and database().execute(
                "SELECT 1 FROM comments WHERE video_id = ? LIMIT 1", (video_id,)).fetchone():
            legacy.extend(video_info(folder).get("comments", []))
    comments = comment_update
    if comments is None and "comments" in changed:
        comments = read_json(paths["comments"], list)
    chat = read_chat(paths["live_chat"]) if "live_chat" in changed else None
    related = read_json(paths["related"], list) if "related" in changed else None
    chapters = None
    if changed & {"info", "chapters"}:
        info = info or video_info(folder)
        chapters = info.get("chapters") or read_json(paths["chapters"], list)

    if "folder" in changed:
        files = {p.name for p in folder.iterdir() if public_asset(folder.parent, video_id, p.name)}
        source = original(folder)
        thumb = next((name for ext in IMAGE_TYPES + ("poster.webp",)
                      if (name := f"{folder.name}.{ext}") in files), None)
        avatar = "channel.jpg" if "channel.jpg" in files else None

    with transaction() as db:
        if "folder" in changed:
            db.execute("""
                INSERT INTO videos (id, original, thumbnail, avatar) VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET original = excluded.original,
                    thumbnail = excluded.thumbnail, avatar = excluded.avatar
            """, (video_id, source.name if source else None, thumb, avatar))
            db.execute("DELETE FROM pending_storage WHERE video_id = ?", (video_id,))
            if location:
                db.execute("INSERT OR REPLACE INTO video_locations VALUES (?, ?)", (video_id, location))
            db.execute("DELETE FROM video_files WHERE video_id = ?", (video_id,))
            db.executemany("INSERT INTO video_files VALUES (?, ?)", ((video_id, name) for name in files))
        if info:
            save_info(db, video_id, info)
        if chapters is not None:
            save_chapters(db, video_id, chapters)
        if comments is not None:
            save_comments(db, video_id, comments, mode="refresh" if comment_update is not None else "replace")
        if legacy:
            save_comments(db, video_id, legacy, mode="timing")
        if chat is not None:
            db.execute("DELETE FROM chat_replay WHERE video_id = ?", (video_id,))
            db.executemany("INSERT INTO chat_replay VALUES (?, ?, ?, ?)",
                           ((video_id, time, index, body) for index, (time, body) in enumerate(chat)))
        if info:
            if info.get("comments"):
                save_comments(db, video_id, info["comments"], mode="append")
            snapshot(db, video_id)
        if related is None and info and info.get("related") and stamps["related"] is None:
            related = info["related"]
        if related is not None:
            save_related(db, video_id, related)
        db.execute("""
            INSERT OR REPLACE INTO imports (video_id, folder, info, comments, chapters, related, live_chat)
            VALUES (:id, :folder, :info, :comments, :chapters, :related, :live_chat)
        """, {"id": video_id, **stamps})


def import_library(roots, extras):
    db = database()
    previous = {row[0] for row in db.execute("SELECT video_id FROM active_imports")}
    locations = dict(db.execute("SELECT video_id, storage_id FROM video_storage"))
    seen = set()
    for location, root in roots.items():
        try:
            if root.is_symlink() or not root.is_dir():
                continue
            folders = sorted(root.iterdir())
        except OSError:
            # Unavailable mounts must not prevent browsing the rest of the library.
            continue
        for folder in folders:
            try:
                key = folder_key(folder)
            except ValueError:
                continue
            if key in seen or folder.is_symlink() or not folder.is_dir():
                continue
            if locations.get(key, 0 if key in previous else location) != location:
                continue
            import_video(folder, extras, location=location)
            seen.add(key)
            previous.discard(key)
    # A removed download must never be offered as playable.
    if previous:
        with transaction() as db:
            for key in previous:
                # Rebuild playback files on reconnect without replaying a partial comment refresh.
                db.execute("UPDATE imports SET folder = NULL WHERE video_id = ?", (key,))
                db.execute("DELETE FROM video_files WHERE video_id = ?", (key,))
                db.execute("UPDATE videos SET original = NULL, thumbnail = NULL, avatar = NULL WHERE id = ?", (key,))

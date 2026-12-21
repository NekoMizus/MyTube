"""Read local download snapshots, exposing only watch-page data."""

from functools import lru_cache
import json
from pathlib import Path
import re

from flask import url_for

from .prepare import VIDEO_ID, VIDEO_TYPES, original

EXTRAS = Path(__file__).parent / "extras"
IMAGE_TYPES = ("webp", "jpg", "png", "jpeg", "avif")
QUALITY = re.compile(r"(\d{2,4})p\.(?:webm|mp4)")
CAPTIONS = re.compile(r"(dub\.)?([a-zA-Z0-9_-]{2,32})\.vtt")
AUDIO = re.compile(r"dub\.([a-zA-Z0-9_-]{2,32})\.(?:opus|m4a|mp3|ogg|webm)")
SUMMARY = ("title", "channel", "duration", "view_count", "timestamp", "upload_date",
           "channel_is_verified")
DETAILS = ("channel_follower_count", "uploader_id", "description", "like_count",
           "chapters", "fps", "height", "language")
COMMENT = ("id", "parent", "author", "text", "like_count", "timestamp", "_time_text",
           "author_is_uploader", "is_favorited", "is_pinned", "author_is_verified")


def library(root):
    return {
        folder.name[2:]: folder
        for folder in sorted(root.glob("yt*"))
        if VIDEO_ID.fullmatch(folder.name[2:]) and not folder.is_symlink() and original(folder)
    }


def public_asset(root, video_id, filename):
    if not VIDEO_ID.fullmatch(video_id):
        return None
    folder = root / f"yt{video_id}"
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


def read_json(path, fallback):
    if not path.is_file() or path.is_symlink():
        return fallback
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def pick(data, keys):
    return {key: data[key] for key in keys if key in data}


@lru_cache(maxsize=128)
def metadata(path, mtime):
    # Discard the large format lists and signed stream URLs before caching.
    return pick(read_json(path, {}), SUMMARY + DETAILS)


def media_url(folder, filename):
    return url_for("media", video_id=folder.name[2:], filename=filename)


def video_info(folder):
    path = folder / (folder.name + ".info.json")
    return metadata(path, path.stat().st_mtime_ns if path.is_file() else None)


def summary(folder):
    info = video_info(folder)
    video_id = folder.name[2:]
    thumb = next((media_url(folder, p.name) for ext in IMAGE_TYPES
                  if (p := folder / f"{folder.name}.{ext}").is_file()), "")
    return {**pick(info, SUMMARY), "id": video_id, "title": info.get("title") or video_id,
            "channel": info.get("channel") or "Local video", "thumbnail": thumb,
            "url": url_for("watch", v=video_id), "local": True}, info


def recommendations(videos, video_id, extras):
    folder = videos[video_id]
    related = [summary(path)[0] for key, path in videos.items() if key != video_id]
    for item in read_json(extras / "related.json", []):
        key = item.get("id") if isinstance(item, dict) else None
        if not isinstance(key, str) or not VIDEO_ID.fullmatch(key) or key in videos:
            continue
        cached = f"related-{key}.jpg"
        thumb = (media_url(folder, cached) if (folder / cached).is_file()
                 else f"https://i.ytimg.com/vi/{key}/mqdefault.jpg")
        related.append({**item, "url": url_for("watch", v=key), "local": False,
                        "thumbnail": thumb})
    return related


def watch_data(videos, video_id):
    folder = videos[video_id]
    extras = EXTRAS / video_id
    current, info = summary(folder)
    files = {p.name: media_url(folder, p.name) for p in folder.iterdir()
             if public_asset(folder.parent, video_id, p.name)}
    current.update(pick(info, DETAILS))
    current["poster"] = files.get(folder.name + ".poster.webp", current["thumbnail"])
    current["previews"] = files.get(folder.name + ".previews.jpg")
    current["chapters"] = info.get("chapters") or read_json(extras / "chapters.json", [])
    sources = [{"height": info.get("height"), "url": files[original(folder).name]}]
    tracks, audio = [], []
    for name, url in sorted(files.items()):
        suffix = name.removeprefix(folder.name + ".")
        if match := QUALITY.fullmatch(suffix):
            sources.append({"height": int(match[1]), "url": url})
        elif match := CAPTIONS.fullmatch(suffix):
            tracks.append({"lang": match[2], "dub": bool(match[1]), "url": url})
        elif match := AUDIO.fullmatch(suffix):
            audio.append({"lang": match[1], "url": url})
    comments = []
    for row in read_json(folder / (folder.name + ".comments.json"), []):
        if not isinstance(row, dict) or not row.get("id"):
            continue
        comment = pick(row, COMMENT)
        avatar = row.get("author_thumbnail") or ""
        if isinstance(avatar, str) and avatar.startswith(
                ("https://yt3.ggpht.com/", "https://yt3.googleusercontent.com/")):
            comment["avatar"] = avatar
        comments.append(comment)
    current["avatar"] = files.get("channel.jpg") or next(
        (c.get("avatar") for c in comments if c.get("author_is_uploader")), None)
    return {"video": current, "sources": sources, "tracks": tracks, "audio": audio,
            "comments": comments, "related": recommendations(videos, video_id, extras)}

"""Stage, validate and publish only the requested playback assets."""

from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import sys

from .accounts import database
from .catalog import IMAGE_TYPES, number, read_json, text, video_info
from .channels import fetch_image, save_images
from .library import index_download
from .prepare import original, previews
from .sources import folder_key, source, video_url
from .storage import ensure_folder, publish, staging, video_folder

CONFIG = Path(__file__).resolve().parents[1] / "config" / "yt-dlp"
LANGUAGE = re.compile(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{1,8}){0,3}")


def extract(temp, folder, kind, *args, stdout=subprocess.DEVNULL, suffix=""):
    key = folder_key(folder)
    program = (["-m", "yt_dlp"] if source(key) == "yt" else [str(Path(__file__).with_name("nico.py"))])
    flags = [] if kind == "comments" else ["--no-write-comments"]
    subprocess.run(
        [sys.executable, *program, "--ignore-config", "--no-plugin-dirs",
         "--config-locations", str(CONFIG / (kind + ".conf")), *flags,
         "--output", f"{folder.name}/{folder.name}{suffix}.%(ext)s", "--match-filters", "!is_live",
         "--socket-timeout", "30", "--no-progress", *args, "--", video_url(key)],
        cwd=temp, stdin=subprocess.DEVNULL, stdout=stdout, timeout=3600, check=True,
    )
    return Path(temp) / folder.name


def known_info(key):
    return database().execute("SELECT * FROM videos WHERE id = ? AND has_info", (key,)).fetchone()


def publish_images(stage, folder):
    for ext in IMAGE_TYPES:
        image = stage / f"{folder.name}.{ext}"
        if image.is_file() and image.stat().st_size:
            publish(image, folder)
            return True
    return False


def download(folder, *, update=False):
    """Only a watch visit may fetch missing media. Combine first-time assets into one extraction."""
    key = folder_key(folder)
    video = original(folder)
    info = None if update else known_info(key)
    needs_video = not video and not update
    if not needs_video and info:
        return
    kind = ("video" if info else "watch") if needs_video else "metadata"
    ensure_folder(folder)
    with staging() as temp:
        stage = extract(temp, folder, kind)
        media = original(stage)
        if needs_video and (not media or not media.stat().st_size):
            raise OSError("Missing video")
        details = None if info else video_info(stage)
        if not info and not details:
            raise OSError("Missing metadata")
        if not info:
            publish_images(stage, folder)
            publish(stage / (folder.name + ".info.json"), folder)
        if needs_video:
            publish(media, folder)
            previews(folder, (details or info)["duration"])
        return details


def thumbnail(video_id):
    """Recover just a missing thumbnail, reusing the metadata already in SQLite."""
    folder = video_folder(video_id)
    if database().execute("""
        SELECT 1 FROM video_cards WHERE id = ? AND (cached_thumbnail OR
        (thumbnail IS NOT NULL AND thumbnail NOT LIKE '%.poster.webp'))
    """, (video_id,)).fetchone():
        return
    if source(video_id) == "yt":
        image = fetch_image(f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg")
        if image:
            with database() as db:
                save_images(db, [(video_id, *image)])
            return
    else:
        ensure_folder(folder)
        with staging() as temp:
            stage = extract(temp, folder, "thumbnail")
            if publish_images(stage, folder):
                index_download(folder)
                return
    raise OSError("No thumbnail")


def nico_comments(rows):
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        try:
            timestamp = int(datetime.fromisoformat(row["postedAt"].replace("Z", "+00:00")).timestamp())
        except (KeyError, ValueError, AttributeError, OverflowError, OSError):
            timestamp = None
        yield {"id": str(row["id"]), "text": text(row.get("body")), "author": text(row.get("userId")),
               "like_count": number(row.get("nicoruCount")), "timestamp": timestamp}


def comments(video_id):
    folder = video_folder(video_id)
    ensure_folder(folder)
    with staging() as temp:
        output = Path(temp) / (folder.name + ".comments.json")
        if source(video_id) == "nv":
            stage = extract(temp, folder, "nico-comments")
            raw = read_json(stage / output.name, list)
            if raw is None:
                raise OSError("Missing comments")
            output.write_text(json.dumps(list(nico_comments(raw))), encoding="utf-8")
        else:
            with output.open("wb") as handle:
                extract(temp, folder, "comments", stdout=handle)
            if read_json(output, list) is None:
                raise OSError("Invalid comments")
        publish(output, folder)
    index_download(folder)


def valid_language(language):
    return language.lower() != "all" and len(language) <= 32 and LANGUAGE.fullmatch(language)


def track(video_id, track_type, language):
    if not valid_language(language):
        raise ValueError("Invalid language")
    folder = video_folder(video_id)
    ensure_folder(folder)
    if track_type == "subtitles":
        args = ["--sub-langs", language]
        suffix = ""
        name = f"{folder.name}.{language}.vtt"
    elif track_type == "dub":
        args = ["--format", f"ba[language={language}]/ba[language^={language}-]"]
        suffix = f".dub.{language}"
        name = folder.name + suffix + ".m4a"
    else:
        raise ValueError("Unknown track")
    if not (folder / name).is_file():
        with staging() as temp:
            stage = extract(temp, folder, track_type, *args, suffix=suffix)
            asset = stage / name
            if not asset.is_file() or not asset.stat().st_size:
                raise OSError("Track unavailable")
            publish(asset, folder)
    index_download(folder)

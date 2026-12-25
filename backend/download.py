"""Stage, validate and publish only the requested playback assets."""

from concurrent.futures import ThreadPoolExecutor, wait
import json
from pathlib import Path
import re
import subprocess
import sys

from flask import abort, current_app, g

from .accounts import FormError, database
from .catalog import IMAGE_TYPES, nico_comments, normalize_info, read_json, text, video_info
from .channels import fetch_image, image_url, save_images
from .downloader import config_args
from .downloader_cookies import cookie_text
from .jobs import report_progress
from .library import index_download
from .pacing import check_worker_delay
from .prepare import original, previews
from .providers import metadata, youtube_js
from .sources import folder_key, source, video_url
from .storage import ensure_folder, publish, staging, video_folder

LANGUAGE = re.compile(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{1,8}){0,3}")


def extract(temp, folder, kind, *args, stdout=subprocess.DEVNULL, suffix=""):
    key = folder_key(folder)
    if source(key) == "nv":
        program = "nico.py"
    elif kind in ("metadata", "watch", "comments"):
        program = "youtube.py"
    else:
        program = "yt_worker.py"
    flags, values = config_args(kind)
    if kind == "comments":
        flags.extend(["--write-subs", "--sub-langs", "live_chat", "--sub-format", "json"])
    else:
        flags.append("--no-write-comments")
    if kind == "watch":
        # before_dl runs after yt-dlp has closed both the thumbnail and info JSON.
        flags.extend(["--print-to-file", "before_dl:%(id)s", "metadata.ready", "--no-simulate"])
    # A rate-limited video can exceed the original one-hour budget even on a fast link.
    timeout = 6 * 3600 if values.get("limit_rate", "0") != "0" else 3600
    with check_worker_delay(temp):
        subprocess.run(
            [sys.executable, str(Path(__file__).with_name(program)), *flags,
             "--output", f"{folder.name}/{folder.name}{suffix}.%(ext)s", "--match-filters", "!is_live",
             "--no-progress", *args, "--", video_url(key)],
            cwd=temp, input=cookie_text().encode("utf-8"), stdout=stdout, timeout=timeout, check=True,
        )
    return Path(temp) / folder.name


def start_transfer(worker, temp, folder, kind, *args, **kwargs):
    app = current_app._get_current_object()
    (Path(temp) / "transfer.json").write_text("{}", encoding="utf-8")

    def run():
        with app.app_context():
            return extract(temp, folder, kind, *args, **kwargs)

    return worker.submit(run)


def finish_transfer(pending, temp):
    path = Path(temp) / "transfer.json"
    previous = {}
    while not pending.done():
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            snapshot = {}
        if snapshot and snapshot != previous:
            report_progress(**snapshot)
            previous = snapshot
        wait([pending], timeout=.5)
    return pending.result()


def known_info(key):
    return database().execute("SELECT * FROM videos WHERE id = ? AND has_info", (key,)).fetchone()


def request_folder(video_id):
    try:
        return video_folder(video_id)
    except ValueError:
        abort(404)


def watch_cached(video_id):
    folder = request_folder(video_id)
    return bool(known_info(video_id) and original(folder))


def publish_images(stage, folder):
    for ext in IMAGE_TYPES:
        image = stage / f"{folder.name}.{ext}"
        if image.is_file() and image.stat().st_size:
            publish(image, folder)
            return True
    return False


def fetch_metadata(temp, folder, *, video_worker=None):
    key = folder_key(folder)
    stage = Path(temp) / folder.name

    def from_dlp():
        pending = None
        if video_worker:
            pending = start_transfer(video_worker, temp, folder, "watch")
            marker = Path(temp) / "metadata.ready"
            while not pending.done() and not marker.exists():
                wait([pending], timeout=.2)
            if not marker.exists():
                pending.result()  # Extraction failures can still use the fallback reader.
        else:
            extract(temp, folder, "metadata")
        details = video_info(stage)
        if not details:
            if pending:
                pending.result()  # Finish using the stage before provider fallback.
            raise OSError("Missing metadata")
        return details, pending

    def from_js():
        if stage.exists():
            # Keep partial outputs from a failed combined extraction out of the fallback.
            stage.rename(Path(temp) / "failed")
        raw = youtube_js("video", key, "metadata")
        if raw.get("id") != key or not text(raw.get("title")):
            raise ValueError("Unexpected video")
        details = normalize_info(raw, key)
        stage.mkdir(exist_ok=True)
        (stage / (folder.name + ".info.json")).write_text(json.dumps(raw), encoding="utf-8")
        image = fetch_image(image_url(raw))
        if image:
            mime, data = image
            (stage / (folder.name + "." + mime.split("/")[1])).write_bytes(data)
        return details, None

    if source(key) == "nv":
        return from_dlp()
    return metadata(from_dlp, from_js)


def download(folder, *, update=False):
    """Publish watch details as soon as available, keeping unfinished media in staging."""
    key = folder_key(folder)
    info = None if update else known_info(key)
    needs_video = not original(folder) and not update
    if not needs_video and info:
        return
    with staging() as temp, ThreadPoolExecutor(max_workers=1) as worker:
        stage = Path(temp) / folder.name
        pending = None
        if not info:
            report_progress("Fetching video details")
            info, pending = fetch_metadata(temp, folder, video_worker=worker if needs_video else None)
            # A pasted ID may reveal its topic only after the first extraction.
            if not folder.exists():
                folder = video_folder(key, topic=info.get("topic"))
            ensure_folder(folder)
            publish_images(stage, folder)
            publish(stage / (folder.name + ".info.json"), folder)
            index_download(folder, info)
        if needs_video:
            report_progress("Starting video transfer")
            if not pending:
                pending = start_transfer(worker, temp, folder, "video")
            finish_transfer(pending, temp)
            report_progress("Saving video")
            media = original(stage)
            if not media or not media.stat().st_size:
                raise OSError("Missing video")
            ensure_folder(folder)
            publish(media, folder)
            index_download(folder)
            report_progress("Building seek previews")
            previews(folder, info["duration"])
            index_download(folder)


def thumbnail_cached(video_id):
    row = database().execute("""
        SELECT cached_thumbnail, thumbnail FROM video_cards WHERE id = ?
    """, (video_id,)).fetchone()
    if not row or row["cached_thumbnail"]:
        return bool(row)
    name = row["thumbnail"]
    if not name or name.endswith(".poster.webp"):
        return False
    path = video_folder(video_id) / name
    return path.is_file() and not path.is_symlink() and path.stat().st_size > 0


def thumbnail(video_id):
    """Recover just a missing thumbnail, reusing the metadata already in SQLite."""
    if thumbnail_cached(video_id):
        return
    report_progress("Fetching thumbnail")
    folder = video_folder(video_id)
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


def comments(video_id):
    report_progress("Fetching comments and replay")
    folder = video_folder(video_id)
    ensure_folder(folder)
    with staging() as temp:
        output = Path(temp) / (folder.name + ".comments.json")
        if source(video_id) == "nv":
            stage = extract(temp, folder, "nico-comments")
            raw = read_json(stage / output.name, list)
            if raw is None:
                raise OSError("Missing comments")
            rows = list(nico_comments(raw))
            output.write_text(json.dumps(rows), encoding="utf-8")
        else:
            chat = Path(temp) / folder.name / (folder.name + ".live_chat.json")
            try:
                with output.open("wb") as handle:
                    extract(temp, folder, "comments", stdout=handle)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                # The video print stage completes before yt-dlp tries the optional replay.
                if not output.stat().st_size:
                    raise
                current_app.logger.warning("Chat replay download failed for %s", video_id)
                chat = None
            rows = read_json(output, list)
            if rows is None:
                raise OSError("Invalid comments")
            if chat and chat.is_file() and chat.stat().st_size:
                publish(chat, folder)
        report_progress("Saving comments")
        publish(output, folder)
    index_download(folder, comment_update=rows)


def valid_language(language):
    return language.lower() != "all" and len(language) <= 32 and LANGUAGE.fullmatch(language)


def track_cached(folder, track_type, language):
    suffix = f".dub.{language}.m4a" if track_type == "dub" else f".{language}.vtt"
    name = folder / (folder.name + suffix)
    return name.is_file() and not name.is_symlink() and name.stat().st_size > 0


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
    if not track_cached(folder, track_type, language):
        report_progress("Fetching subtitles" if track_type == "subtitles" else "Fetching dubbed audio")
        with staging() as temp, ThreadPoolExecutor(max_workers=1) as worker:
            if track_type == "dub":
                pending = start_transfer(worker, temp, folder, track_type, *args, suffix=suffix)
                stage = finish_transfer(pending, temp)
            else:
                stage = extract(temp, folder, track_type, *args, suffix=suffix)
            asset = stage / name
            if not asset.is_file() or not asset.stat().st_size:
                raise OSError("Track unavailable")
            publish(asset, folder)
    index_download(folder)


def request_video(video_id, asset, language, queue):
    if asset == "watch":
        if watch_cached(video_id):
            return None
        return queue("watch", video_id=video_id)
    folder = request_folder(video_id)
    if asset == "metadata":
        return queue("metadata", video_id=video_id, update=True)
    if not database().execute("SELECT 1 FROM videos WHERE id = ?", (video_id,)).fetchone():
        abort(404)
    if asset == "comments":
        if "comments" not in g.permissions:
            abort(403)
        return queue("comments", video_id=video_id)
    if asset == "thumbnail":
        if thumbnail_cached(video_id):
            return None
        return queue("thumbnail", video_id=video_id)
    if asset in ("subtitles", "dub"):
        if not valid_language(language):
            raise FormError("Use a language code such as en or pt-BR.")
        if track_cached(folder, asset, language):
            index_download(folder)
            return None
        return queue(asset, video_id=video_id, track_type=asset, language=language)
    abort(404)

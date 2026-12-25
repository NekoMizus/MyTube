"""Metadata provider selection. Only yt-dlp is used for downloading video streams."""

import json
from pathlib import Path
import subprocess

from flask import abort, current_app, g
from yt_dlp.utils import YoutubeDLError

from .accounts import database
from .downloader import config_args
from .downloader_cookies import cookie_header, cookie_options
from .events import record
from .pacing import check_worker_delay
from .storage import staging

PROVIDERS = {"yt-dlp": "yt-dlp", "youtube-js": "YouTube.js"}


def preferred():
    return database().execute("SELECT provider FROM download_preferences WHERE id = 1").fetchone()[0]


def set_preferred(provider):
    if provider not in PROVIDERS:
        abort(400)
    with database() as db:
        db.execute("UPDATE download_preferences SET provider = ? WHERE id = 1", (provider,))


def youtube_js(kind, key, mode):
    node = current_app.config["NODE"]
    if not node:
        raise OSError("YouTube.js unavailable")
    search = kind == "search"
    with staging() as temp:
        # Keep credentials and search text out of the process list.
        payload = {"cookie": cookie_header("https://www.youtube.com/"), "query": key if search else None}
        timeout = {"search": 20, "video": 60}.get(kind, 600)
        if not search:
            payload["delay"] = g.get("queue_options", {}).get("sleep_requests", 0)
            # Allow time for paced initialization and continuation requests.
            timeout += payload["delay"] * (5 if kind == "video" else 300)
        with check_worker_delay(temp):
            subprocess.run([node, str(Path(__file__).with_name("youtube.mjs")), kind, "" if search else key, mode],
                           input=json.dumps(payload).encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=timeout, cwd=temp, check=True)
        output = Path(temp) / "metadata.json"
        if output.is_symlink() or output.stat().st_size > 128 * 1024 * 1024:
            raise ValueError("Unexpected provider output")
        data = json.loads(output.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Missing metadata")
    return data


def metadata(yt_dlp, youtube):
    """Run the preferred reader once, then use the other reader for a failed or invalid response."""
    first = preferred()
    primary, backup = (youtube, yt_dlp) if first == "youtube-js" else (yt_dlp, youtube)
    try:
        return primary()
    except (OSError, ValueError, subprocess.SubprocessError, YoutubeDLError) as exc:
        record("download", f"{PROVIDERS[first]} metadata fallback", detail=type(exc).__name__)
        return backup()


def listing_options(kind, *, videos):
    from yt_dlp import parse_options

    args, values = config_args(kind)
    options = parse_options(args).ydl_opts | cookie_options()
    if values.get("approximate_date") == "off":
        options["extractor_args"].get("youtubetab", {}).pop("approximate_date", None)
    if videos:
        options.pop("playlist_items", None)
    else:
        options["playlist_items"] = "0"
    return options

"""Shared download pacing and yt-dlp options layered over per-task config files."""

from dataclasses import dataclass, replace
from pathlib import Path
from time import monotonic, sleep

from flask import g

from .accounts import FormError, database
from .pacing import SourceBusy

CONFIG = Path(__file__).resolve().parents[1] / "config" / "yt-dlp"


@dataclass(frozen=True)
class Option:
    label: str
    hint: str
    default: str
    minimum: int = 0
    maximum: int = 0
    choices: dict | None = None

    def validate(self, value):
        if self.choices:
            if value not in self.choices:
                raise FormError(f"Choose an available option for {self.label.lower()}.")
            return value
        if not (value.isascii() and value.isdecimal() and len(value) <= 10
                and self.minimum <= int(value) <= self.maximum):
            raise FormError(f"{self.label} must be a whole number from {self.minimum} to {self.maximum}.")
        return str(int(value))


@dataclass(frozen=True)
class Config:
    label: str
    description: str
    fields: dict[str, Option]
    extra: dict[str, Option]
    parent: str | None = None

    @property
    def options(self):
        return self.fields | self.extra


QUEUE = {
    "job_delay": Option("Job delay", "Seconds after a download before the next job starts.", "15", 0, 3600),
    "failure_delay": Option("Failure delay", "Minimum seconds to wait after a failed job.", "120", 0, 86400),
    "sleep_requests": Option("Request delay", "Seconds between metadata requests and archive ranges.", "2", 0, 60),
    "thumbnail_delay": Option("Artwork delay", "Seconds between image requests in a listing.", "1", 0, 60),
    "limit_rate": Option("Speed limit", "KiB per second per media transfer or archive. Use 0 for unlimited.",
                         "2048", 0, 10_000_000),
}
CONNECTION = {
    "socket_timeout": Option("Connection timeout", "Seconds to wait for a network response.", "30", 1, 300),
    "extractor_retries": Option("Extraction retries", "Attempts after a failed lookup. Use 0 to skip retries.", "3", 0, 20),
}
NETWORK = {
    "sleep_requests": replace(QUEUE["sleep_requests"], hint="Seconds between yt-dlp requests for details."),
    "ip_version": Option("IP version", "Choose which network to use.", "auto",
                         choices={"auto": "Automatic", "4": "IPv4 only", "6": "IPv6 only"}),
}
TRANSFER = {
    "limit_rate": replace(QUEUE["limit_rate"], hint="KiB per second per transfer. Use 0 for unlimited."),
    "retries": Option("Download retries", "Attempts after a failed download.", "3", 0, 50),
    "concurrent_fragments": Option("Parallel fragments", "Parts of a split stream to fetch at once.", "1", 1, 16),
    "fragment_retries": Option("Fragment retries", "Attempts after one part of a stream fails.", "3", 0, 50),
    **NETWORK,
}
VIDEO = {
    "format": Option("Video format", "Falls back to the best available format with sound.", "webm",
                     choices={"webm": "Prefer WebM", "mp4": "Prefer MP4", "best": "Best available"}),
    "height": Option("Maximum resolution", "The download fails if no stream fits this limit.", "any",
                     choices={"any": "No limit", **{str(h): f"{h}p" for h in (2160, 1440, 1080, 720, 480, 360, 240, 144)}}),
    **CONNECTION,
}
LISTING = {
    "approximate_date": Option("YouTube upload dates", "Estimate dates from labels like “2 days ago”.", "on",
                               choices={"on": "Allow estimates", "off": "Exact dates only"}),
    **CONNECTION,
    "socket_timeout": replace(CONNECTION["socket_timeout"], default="20"),
}
SUBTITLE_DELAY = Option("Track delay", "Seconds to wait before downloading each track.", "2", 0, 60)
CONFIGS = {
    "queue": Config("Queue rate limits", "Applies to everyone, including admins and batch downloads. "
                    "Individual yt-dlp profiles can override the request delay and speed limit.", QUEUE, {}),
    "video": Config("Video", "Sets the defaults for new videos and retries. First watch can override these settings.",
                    VIDEO, TRANSFER),
    "watch": Config("First watch", "Downloads a video and its details together. Empty fields use Video settings.",
                    VIDEO, TRANSFER, "video"),
    "metadata": Config("Video metadata", "Fetches missing details or updates a saved video without downloading it again.", {
        "manifests": Option("YouTube stream details", "Skip extra requests for HLS and DASH streams.", "all",
                            choices={"all": "Include all streams", "skip": "Skip HLS and DASH"}),
        **CONNECTION,
    }, NETWORK),
    "thumbnail": Config("Nico thumbnails", "Repairs missing Nico artwork. MyTube fetches YouTube images directly.", {
        "thumbnail_format": Option("Image format", "FFmpeg converts the image if needed.", "original",
                                   choices={"original": "Keep original", "jpg": "JPEG", "webp": "WebP", "png": "PNG"}),
        **CONNECTION,
    }, NETWORK),
    "comments": Config("YouTube comments", "Applies when someone chooses Update comments on a YouTube video.", {
        "comment_sort": Option("Comment order", "Choose which comments to fetch first.", "new",
                               choices={"new": "Newest first", "top": "Top comments first"}),
        "max_comments": Option("Comment limit", "Includes replies. Use 0 for all available comments.", "0", 0, 1_000_000),
        **CONNECTION,
    }, NETWORK),
    "nico-comments": Config("Nico comments", "Nico supplies comments as a separate text track.",
                            {"sleep_subtitles": SUBTITLE_DELAY, **CONNECTION}, NETWORK),
    "subtitles": Config("Subtitles", "Saves the requested language as WebVTT for the player.", {
        "subtitle_source": Option("Caption source", "When both are available, uploaded captions take priority.", "both",
                                  choices={"both": "Uploaded or automatic", "manual": "Uploaded only",
                                           "auto": "Automatic only"}),
        **CONNECTION,
    }, {"sleep_subtitles": SUBTITLE_DELAY, **NETWORK}),
    "dub": Config("Dubbed audio", "Saves the requested audio language as an M4A track.", {
        "audio_quality": Option("Audio bitrate", "Applies only when FFmpeg needs to re-encode the audio.", "auto",
                                choices={"auto": "Automatic", **{str(k): f"{k} kbps" for k in (64, 96, 128, 192, 256, 320)}}),
        **CONNECTION,
    }, TRANSFER),
    "playlist": Config("Playlists", "Applies to playlist imports and refreshes. Channels and Shorts use these defaults.",
                       LISTING, NETWORK),
    "channel": Config("Channels", "Imports and refreshes YouTube channels. Empty fields use the playlist defaults.",
                      LISTING, NETWORK, "playlist"),
    "shorts": Config("Shorts", "Fetches a YouTube channel’s Shorts list. Empty fields use the playlist defaults.",
                     LISTING, NETWORK, "playlist"),
}


def overrides(kind):
    """Explicit task and parent settings take precedence over shared queue settings."""
    profile = CONFIGS[kind]
    fields = profile.options
    current, inherited = {}, {}
    rows = database().execute("""
        SELECT config, name, value FROM downloader_options WHERE config IN (?, ?, 'queue')
        ORDER BY config = 'queue' DESC
    """, (kind, profile.parent))
    for config, name, value in rows:
        if name in fields:
            target = current if config == kind else inherited
            target[name] = fields[name].validate(value)
    return current, inherited


def queue_options():
    values, _ = overrides("queue")
    return {name: int(values.get(name, field.default)) for name, field in QUEUE.items()}


def pace_request(option="sleep_requests"):
    """Space direct requests in one job. Interactive searches have no queue context."""
    if not g or not g.get("running_job"):
        return
    delay = g.queue_options[option]
    if "last_request" in g:
        remaining = g.last_request + delay - monotonic()
        if remaining > 0:
            sleep(remaining)
    g.last_request = monotonic()


def check_response(response):
    if g and g.get("running_job") and response.status_code in (429, 503):
        raise SourceBusy(response.headers.get("Retry-After"))


def save_options(kind, changes):
    fields = CONFIGS[kind].options
    values = [(kind, key, fields[key].validate(value)) for key, value in changes.items() if value]
    with database() as db:
        db.executemany("DELETE FROM downloader_options WHERE config = ? AND name = ?",
                       ((kind, key) for key in changes))
        db.executemany("INSERT INTO downloader_options (config, name, value) VALUES (?, ?, ?)", values)


def video_format(preference, height):
    limit = "" if height == "any" else f"[height<={height}]"
    fallback = f"bv*{limit}+ba/b{limit}"
    if preference == "best":
        return fallback
    video = f"[ext={preference}]{limit}"
    audio = "m4a" if preference == "mp4" else "webm"
    return f"bv{video}+ba[ext={audio}]/b{video}/{fallback}"


def config_args(kind):
    """Only translate known settings. Output paths, URLs and job-specific flags stay with the caller."""
    current, inherited = overrides(kind)
    values = inherited | current
    args = ["--ignore-config", "--no-plugin-dirs", "--config-locations", str(CONFIG / (kind + ".conf"))]
    fields = CONFIGS[kind].options
    for key in ("sleep_requests", "sleep_subtitles", "limit_rate", "retries", "fragment_retries"):
        if key in fields:
            values.setdefault(key, fields[key].default)
    for retry in ("http", "fragment", "extractor"):
        args.extend(["--retry-sleep", retry + ":exp=5:60"])
    if kind in ("video", "watch", "dub"):
        args.extend(["--sleep-interval", values["sleep_requests"]])
    if kind not in ("playlist", "channel", "shorts"):
        values.setdefault("socket_timeout", CONNECTION["socket_timeout"].default)
    for key in ("socket_timeout", "extractor_retries", "sleep_requests", "retries", "fragment_retries",
                "concurrent_fragments", "sleep_subtitles"):
        if key in values:
            args.extend(["--" + key.replace("_", "-"), values[key]])
    if values.get("ip_version") in ("4", "6"):
        args.append("--force-ipv" + values["ip_version"])
    if values.get("limit_rate", "0") != "0":
        args.extend(["--limit-rate", values["limit_rate"] + "K"])
    if "format" in values or "height" in values:
        preference = values.get("format", VIDEO["format"].default)
        height = values.get("height", VIDEO["height"].default)
        args.extend(["--format", video_format(preference, height)])
    if values.get("thumbnail_format", "original") != "original":
        args.extend(["--convert-thumbnails", values["thumbnail_format"]])
    if values.get("audio_quality", "auto") != "auto":
        args.extend(["--audio-quality", values["audio_quality"] + "K"])
    if values.get("subtitle_source") == "manual":
        args.append("--no-write-auto-subs")
    elif values.get("subtitle_source") == "auto":
        args.append("--no-write-subs")
    if values.get("manifests") == "skip" or "comment_sort" in values or "max_comments" in values:
        # yt-dlp replaces all arguments for the extractor, including the config's skip list.
        youtube = "youtube:skip=hls,dash,translated_subs"
        if "comment_sort" in values:
            youtube += ";comment_sort=" + values["comment_sort"]
        if values.get("max_comments", "0") != "0":
            youtube += ";max_comments=" + values["max_comments"]
        args.extend(["--extractor-args", youtube])
    return args, values

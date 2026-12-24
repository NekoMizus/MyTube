"""Generate optional offline playback assets next to a yt-dlp download."""

import argparse
import logging
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .sources import VIDEO_ID

VIDEOS = Path(__file__).resolve().parents[1] / "src" / "videos"
VIDEO_TYPES = ("webm", "mp4", "m4v", "mkv", "mov")


def original(folder):
    for ext in VIDEO_TYPES:
        path = folder / f"{folder.name}.{ext}"
        if path.is_file() and not path.is_symlink():
            return path
    return None


def render(source, suffix, *options):
    output = source.with_suffix(suffix)
    if output.exists():
        return
    print("Creating", output.name, flush=True)
    with TemporaryDirectory(dir=source.parent, prefix=".mytube-stage-") as temp:
        temporary = Path(temp) / output.name
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(source),
             *options, str(temporary)], check=True, timeout=3600,
        )
        temporary.replace(output)


def preview_interval(duration):
    # Bound the contact sheet to 720 frames even for multi-hour videos.
    return max(5, math.ceil(duration / 720))


def previews(folder, duration):
    source = original(folder)
    if not source or not duration:
        return
    interval = preview_interval(duration)
    rows = int(duration // (10 * interval)) + 1
    try:
        render(source, ".previews.jpg", "-vf",
               f"fps=1/{interval}:start_time=0:round=up,scale=160:90,tile=10x{rows}",
               "-frames:v", "1", "-q:v", "3")
    except (OSError, subprocess.SubprocessError) as exc:
        logging.getLogger(__name__).warning("Seek preview unavailable (%s)", type(exc).__name__)


def prepare(folder, heights, info):
    source = original(folder)
    if not source:
        raise SystemExit(f"No video in {folder}")
    render(source, ".poster.webp", "-ss", "2", "-frames:v", "1", "-quality", "91")
    previews(folder, info.get("duration"))
    for height in heights:
        if height < (info.get("height") or 1080):
            render(source, f".{height}p.webm", "-vf", f"scale=-2:{height}",
                   "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "6",
                   "-threads", "6", "-row-mt", "1", "-tile-columns", "2",
                   "-crf", "34", "-b:v", "0", "-g", "120",
                   "-c:a", "libopus", "-b:a", "96k")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", help="YouTube video ID or Nico ID prefixed with nv:")
    parser.add_argument("--heights", type=int, nargs="*", default=[360, 480, 720],
                        choices=[144, 240, 360, 480, 720, 1080, 1440])
    args = parser.parse_args()
    if not VIDEO_ID.fullmatch(args.id):
        parser.error("Invalid video ID")
    from .app import create_api_app
    from .accounts import database
    from .library import index_download
    from .storage import video_folder

    with create_api_app().app_context():
        folder = video_folder(args.id)
        row = database().execute("SELECT duration, height FROM videos WHERE id = ?", (args.id,)).fetchone()
        prepare(folder, args.heights, dict(row) if row else {})
        index_download(folder)

"""Generate optional offline playback assets next to a yt-dlp download."""

import argparse
from pathlib import Path
import re
import subprocess

VIDEOS = Path(__file__).parent / "videos"
VIDEO_ID = re.compile(r"[a-zA-Z0-9_-]{11}")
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
    temporary = output.with_suffix(".part" + output.suffix)
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(source),
         *options, str(temporary)], check=True,
    )
    temporary.replace(output)


def prepare(folder, heights, info):
    source = original(folder)
    if not source:
        raise SystemExit(f"No video in {folder}")
    render(source, ".poster.webp", "-ss", "2", "-frames:v", "1", "-quality", "91")
    # One preview every five seconds, ten tiles across.
    duration = info.get("duration")
    if duration and duration <= 3600:
        rows = int(duration // 50) + 1
        render(source, ".previews.jpg", "-vf", f"fps=1/5,scale=160:90,tile=10x{rows}",
               "-frames:v", "1", "-q:v", "3")
    for height in heights:
        if height < (info.get("height") or 1080):
            render(source, f".{height}p.webm", "-vf", f"scale=-2:{height}",
                   "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "6",
                   "-threads", "6", "-row-mt", "1", "-tile-columns", "2",
                   "-crf", "34", "-b:v", "0", "-g", "120",
                   "-c:a", "libopus", "-b:a", "96k")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", help="YouTube video ID")
    parser.add_argument("--heights", type=int, nargs="*", default=[360, 480, 720],
                        choices=[144, 240, 360, 480, 720, 1080, 1440])
    args = parser.parse_args()
    if not VIDEO_ID.fullmatch(args.id):
        parser.error("Expected an 11-character video ID")
    from app import create_app
    from .accounts import database
    from .library import index_download

    with create_app().app_context():
        folder = VIDEOS / f"yt{args.id}"
        row = database().execute("SELECT duration, height FROM videos WHERE id = ?", (args.id,)).fetchone()
        prepare(folder, args.heights, dict(row) if row else {})
        index_download(folder)

"""Fill missing watch assets with a single, isolated yt-dlp run."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .accounts import database
from .catalog import CAPTIONS, IMAGE_TYPES, video_info
from .prepare import original

CONFIG = Path(__file__).resolve().parents[1] / "config" / "yt-dlp"


def download(folder):
    """Return newly validated metadata so the importer can reuse it."""
    video = original(folder)
    info = database().execute("SELECT 1 FROM videos WHERE id = ? AND has_info", (folder.name[2:],)).fetchone()
    if video and info:
        return
    if video:
        config = "metadata.conf"
    elif info:
        config = "video.conf"
    else:
        config = "watch.conf"
    folder.mkdir(parents=True, exist_ok=True)

    # Stage the files until yt-dlp has merged the streams. Allow optional subtitle
    # errors, then check the required outputs even if yt-dlp exits successfully.
    with TemporaryDirectory(dir=folder) as temp:
        subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-plugin-dirs",
             "--config-locations", str(CONFIG / config), "--no-write-comments",
             "--output", "yt%(id)s/yt%(id)s.%(ext)s", "--match-filters", "!is_live",
             "--socket-timeout", "30", "--no-progress", "--ignore-errors",
             "--", f"https://www.youtube.com/watch?v={folder.name[2:]}"],
            cwd=temp, stdin=subprocess.DEVNULL, timeout=3600, check=True,
        )
        stage = Path(temp) / folder.name
        source = original(stage)
        if not video and (not source or not source.stat().st_size):
            raise OSError("Missing video")
        details = None if info else video_info(stage)
        if not info and not details:
            raise OSError("Missing metadata")

        for asset in stage.glob(folder.name + ".*"):
            suffix = asset.name[len(folder.name) + 1:]
            target = folder / asset.name
            if (suffix in IMAGE_TYPES or CAPTIONS.fullmatch(suffix)) and not target.exists():
                asset.replace(target)
        if not info:
            name = folder.name + ".info.json"
            (stage / name).replace(folder / name)
        if not video:
            source.replace(folder / source.name)
        return details

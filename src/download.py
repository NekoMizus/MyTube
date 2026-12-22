"""Fill missing watch assets with a single, isolated yt-dlp run."""

from pathlib import Path
import subprocess
import sys

from .accounts import database
from .catalog import IMAGE_TYPES, video_info
from .prepare import original
from .sources import folder_key, video_url
from .storage import ensure_folder, publish, staging

CONFIG = Path(__file__).resolve().parents[1] / "config" / "yt-dlp"


def download(folder, *, update=False):
    """Return newly validated metadata so the importer can reuse it."""
    video = original(folder)
    info = not update and database().execute(
        "SELECT 1 FROM videos WHERE id = ? AND has_info", (folder_key(folder),)).fetchone()
    if video and info:
        return
    if video or update:
        config = "metadata.conf"
    elif info:
        config = "video.conf"
    else:
        config = "watch.conf"
    ensure_folder(folder)

    # Stage the files until yt-dlp has merged the streams. Check the required
    # outputs even if yt-dlp exits successfully.
    with staging() as temp:
        subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-plugin-dirs",
             "--config-locations", str(CONFIG / config), "--no-write-comments",
             "--output", f"{folder.name}/{folder.name}.%(ext)s", "--match-filters", "!is_live",
             "--socket-timeout", "30", "--no-progress", "--ignore-errors",
             "--", video_url(folder_key(folder))],
            cwd=temp, stdin=subprocess.DEVNULL, timeout=3600, check=True,
        )
        stage = Path(temp) / folder.name
        source = original(stage)
        if not video and not update and (not source or not source.stat().st_size):
            raise OSError("Missing video")
        details = None if info else video_info(stage)
        if not info and not details:
            raise OSError("Missing metadata")

        for asset in stage.glob(folder.name + ".*"):
            suffix = asset.name[len(folder.name) + 1:]
            target = folder / asset.name
            if suffix in IMAGE_TYPES and (update or not target.exists()):
                publish(asset, folder)
        if not info:
            name = folder.name + ".info.json"
            publish(stage / name, folder)
        if not video and not update:
            publish(source, folder)
        return details

"""MyTube API and background workers."""

from pathlib import Path

from flask import Flask

from .accounts import init_accounts, purge_expired_accounts, transaction
from .api import init_api
from .channel_playlists import refresh_playlists
from .channels import refresh
from .download import comments, download, thumbnail, track
from .duplicates import repair_channel_merges
from .events import log_request, record
from .jobs import DownloadQueue, init_jobs
from .library import index_download, init_library
from .notifications import init_notifications
from .playlists import refresh_playlist
from .prepare import VIDEOS
from .recommendations import init_recommendations
from .relocation import relocate
from .storage import video_folder
from .youniverse import init_youniverse, remote_import


ROOT = Path(__file__).resolve().parents[1]


def create_api_app(config=None):
    """The API alone owns the catalog, storage and background work."""
    app = Flask(__name__, root_path=str(ROOT), instance_path=str(ROOT / "instance"),
                static_folder=None, template_folder=None)
    app.config.from_mapping(
        VIDEOS=VIDEOS, STAGING=Path(app.root_path), NODE="node",
        DOWNLOADER_COOKIES=Path.home() / ".mytube" / "cookies.txt",
        DATABASE=Path(app.instance_path) / "accounts.sqlite3",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config:
        app.config.update(config)
    init_accounts(app)
    init_recommendations(app)
    init_library(app)
    init_youniverse(app)
    with app.app_context():
        init_jobs()
        with transaction() as db:
            purge_expired_accounts(db)
            repair_channel_merges(db)
        record("system", "Library initialized")
    app.after_request(log_request)
    init_api(app)

    def watch_job(video_id, update=False):
        folder = video_folder(video_id)
        if folder.exists():
            index_download(folder)
        if update:
            download(folder, update=True)
        else:
            download(folder)

    DownloadQueue(app, {"watch": watch_job, "metadata": watch_job, "channel": refresh, "shorts": refresh,
                        "channel_playlists": refresh_playlists, "thumbnail": thumbnail, "comments": comments,
                        "playlist": refresh_playlist, "subtitles": track, "dub": track, "storage": relocate})

    DownloadQueue(app, {"youniverse": remote_import}, bulk=True)
    init_notifications(app)

    @app.after_request
    def protect(response):
        response.cache_control.no_store = True
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    return app


if __name__ == "__main__":
    create_api_app().run(port=5001)

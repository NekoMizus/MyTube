"""MyTube API and optional built-in website."""

from pathlib import Path

from flask import Flask, g, request

from src.accounts import init_accounts, purge_expired_accounts, transaction
from src.api import init_api
from src.channels import refresh
from src.download import comments, download, thumbnail, track
from src.events import log_request, record
from src.jobs import DownloadQueue, init_jobs
from src.library import index_download, init_library
from src.notifications import init_notifications
from src.playlists import refresh_playlist
from src.prepare import VIDEOS
from src.recommendations import init_recommendations
from src.storage import video_folder
from src.youniverse import init_youniverse, remote_import


def create_api_app(config=None):
    """Run without HTML, static assets, legacy routes or cookie authentication."""
    return create_app({**(config or {}), "API_ONLY": True})


def create_app(config=None):
    api_only = (config or {}).get("API_ONLY", False)
    app = Flask(__name__, static_folder=None if api_only else "src/static",
                template_folder=None if api_only else "src/templates")
    app.config.from_mapping(
        API_ONLY=api_only, VIDEOS=VIDEOS, STAGING=Path(app.root_path), NODE="node",
        DATABASE=Path(app.instance_path) / "accounts.sqlite3",
        SESSION_COOKIE_NAME="mytube", SESSION_COOKIE_SAMESITE="Lax",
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
        record("system", "Library initialized")
    app.after_request(log_request)
    init_api(app)
    if api_only:
        # Return shareable website deep links in resource data without serving those routes.
        for endpoint, path in (("home", "/"), ("watch", "/watch"), ("playlists.view", "/playlist")):
            app.add_url_rule(path, endpoint, build_only=True)
    else:
        from src.web import init_website
        init_website(app)

    def watch_job(video_id, update=False):
        folder = video_folder(video_id)
        if folder.exists():
            index_download(folder)
        if update:
            download(folder, update=True)
        else:
            download(folder)

    DownloadQueue(app, {"watch": watch_job, "metadata": watch_job, "channel": refresh, "shorts": refresh,
                        "thumbnail": thumbnail, "comments": comments, "playlist": refresh_playlist,
                        "subtitles": track, "dub": track})

    DownloadQueue(app, {"youniverse": remote_import}, bulk=True)
    init_notifications(app)

    @app.after_request
    def protect(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Only the signed-in app's browsing views can sit behind a miniplayer.
        embedded = (g.get("user") and "watch" in g.permissions and response.mimetype == "text/html"
                    and (request.endpoint in ("home", "playback.clips") or request.blueprint == "playlists"
                         or request.path.startswith("/settings"))
                    and (request.headers.get("Sec-Fetch-Dest") == "iframe" or request.args.get("_mini") == "1"))
        ancestors = "'self'" if embedded else "'none'"
        response.headers["Content-Security-Policy"] = (
            f"default-src 'self'; media-src 'self' blob:; object-src 'none'; frame-ancestors {ancestors}; "
            "base-uri 'none'; form-action 'self'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' https://i.ytimg.com "
            "https://yt3.ggpht.com https://yt3.googleusercontent.com "
            "https://img.cdn.nimg.jp https://nicovideo.cdn.nimg.jp"
        )
        return response

    return app


if __name__ == "__main__":
    create_app().run()

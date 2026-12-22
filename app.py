"""Local MyTube library and watch pages."""

from pathlib import Path
import subprocess
from threading import Lock

from flask import Flask, abort, g, render_template, request, send_from_directory

from src.accounts import init_accounts
from src.admin import admin
from src.auth import auth
from src.catalog import public_asset
from src.channels import channels
from src.download import download
from src.events import log_request, record
from src.library import first_video, home_data, index_download, init_library, sync_library, watch_data
from src.prepare import VIDEO_ID, VIDEOS


def create_app(config=None):
    app = Flask(__name__, static_folder="src/static", template_folder="src/templates")
    app.config.from_mapping(
        VIDEOS=VIDEOS, DATABASE=Path(app.instance_path) / "accounts.sqlite3",
        SESSION_COOKIE_NAME="mytube", SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config:
        app.config.update(config)
    init_accounts(app)
    init_library(app)
    with app.app_context():
        record("system", "Library initialized")
    app.after_request(log_request)
    app.register_blueprint(auth)
    app.register_blueprint(admin)
    app.register_blueprint(channels)
    app.extensions["channel_lock"] = Lock()
    download_lock = Lock()

    def video_folder(video_id):
        if not VIDEO_ID.fullmatch(video_id):
            abort(404)
        folder = Path(app.config["VIDEOS"]) / f"yt{video_id}"
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            abort(404)
        return folder

    @app.after_request
    def protect(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' https://i.ytimg.com "
            "https://yt3.ggpht.com https://yt3.googleusercontent.com"
        )
        return response

    @app.get("/")
    def home():
        data = home_data(allow_download="download" in g.permissions, channel=request.args.get("channel"))
        return render_template("home.html", data=data)

    @app.get("/watch")
    def watch():
        sync_library()
        video_id = request.args["v"] if "v" in request.args else first_video()
        if video_id is None:
            return render_template("empty.html")
        video_folder(video_id)
        can_download = "download" in g.permissions
        data = watch_data(video_id, allow_download=can_download, allow_comments="comments" in g.permissions)
        if not data:
            if not can_download:
                return render_template("denied.html", message="You can only watch videos already in the library."), 403
            return render_template("empty.html", download_id=video_id)
        has_info = data.pop("has_info")
        return render_template("watch.html", data=data,
                               download_id=video_id if can_download and not has_info else None)

    @app.post("/watch/download/<video_id>")
    def download_video(video_id):
        if "download" not in g.permissions or request.headers.get("X-MyTube") != "watch":
            abort(403)
        folder = video_folder(video_id)
        if not download_lock.acquire(blocking=False):
            return "", 202, {"Retry-After": "2"}
        try:
            if folder.exists():
                index_download(folder)
            info = download(folder)
            index_download(folder, info)
        except (OSError, subprocess.SubprocessError) as error:
            app.logger.warning("Download failed for %s (%s)", video_id, type(error).__name__)
            abort(502)
        finally:
            download_lock.release()
        return "", 204

    @app.get("/media/<video_id>/<filename>")
    def media(video_id, filename):
        asset = public_asset(Path(app.config["VIDEOS"]), video_id, filename)
        if asset is None:
            abort(404)
        return send_from_directory(asset.parent, asset.name, conditional=True)

    return app


if __name__ == "__main__":
    create_app().run()

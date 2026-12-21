"""Local MyTube library and watch pages."""

from pathlib import Path
import subprocess
from threading import Lock

from flask import Flask, abort, render_template, request, send_from_directory

from src.download import download
from src.library import home_data, library, public_asset, video_info, watch_data
from src.prepare import VIDEO_ID, VIDEOS


def create_app(config=None):
    app = Flask(__name__, static_folder="src/static", template_folder="src/templates")
    app.config["VIDEOS"] = VIDEOS
    if config:
        app.config.update(config)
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
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' https://i.ytimg.com "
            "https://yt3.ggpht.com https://yt3.googleusercontent.com"
        )
        return response

    @app.get("/")
    def home():
        return render_template("home.html", data=home_data(Path(app.config["VIDEOS"])))

    @app.get("/watch")
    def watch():
        videos = library(Path(app.config["VIDEOS"]))
        video_id = request.args.get("v", next(iter(videos), None))
        if video_id is None:
            return render_template("empty.html")
        folder = video_folder(video_id)
        if video_id not in videos:
            return render_template("empty.html", download_id=video_id)
        return render_template("watch.html", data=watch_data(videos, video_id),
                               download_id=video_id if not video_info(folder) else None)

    @app.post("/watch/download/<video_id>")
    def download_video(video_id):
        # Require a same-origin script request, not a form submission or a prefetch.
        if request.headers.get("X-MyTube") != "watch":
            abort(403)
        folder = video_folder(video_id)
        if not download_lock.acquire(blocking=False):
            return "", 202, {"Retry-After": "2"}
        try:
            download(folder)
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

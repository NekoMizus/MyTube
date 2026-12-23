"""Local MyTube library and watch pages."""

from pathlib import Path
from urllib.parse import urlencode

from flask import Flask, abort, g, redirect, render_template, request, send_from_directory, url_for

from src.accounts import database, init_accounts, purge_expired_accounts, transaction
from src.admin import admin
from src.auth import auth
from src.catalog import public_asset
from src.channels import channels, refresh
from src.download import (comments, download, thumbnail, thumbnail_cached, track, track_cached, valid_language,
                          watch_cached)
from src.duplicates import report_channel, report_duplicate
from src.events import log_request, record
from src.jobs import DownloadQueue, init_jobs, submit
from src.library import (canonical_id, first_video, home_data, index_download, init_library, library_choices,
                         preview_filename, sidebar_data, sync_library, watch_data)
from src.notifications import init_notifications
from src.playback import playback, shared_clip
from src.playlists import playback as playlist_playback, playlists, refresh_playlist
from src.prepare import VIDEOS
from src.recommendations import init_recommendations, scoring_settings
from src.search import results, search
from src.sources import NICO_ID, SHORT_URL, YOUTUBE_ID
from src.sponsorblock import sponsor_segments
from src.storage import video_folder
from src.youniverse import init_youniverse, remote_import


def create_app(config=None):
    app = Flask(__name__, static_folder="src/static", template_folder="src/templates")
    app.config.from_mapping(
        VIDEOS=VIDEOS, STAGING=Path(app.root_path), NODE="node",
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
    app.register_blueprint(auth)
    app.register_blueprint(admin)
    app.register_blueprint(channels)
    app.register_blueprint(playlists)
    app.register_blueprint(playback)
    app.register_blueprint(search)
    app.post("/duplicates")(report_duplicate)
    app.post("/duplicates/channels")(report_channel)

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

    def checked_folder(video_id):
        try:
            return video_folder(video_id)
        except ValueError:
            abort(404)

    @app.template_global()
    def sidebar_channels():
        return sidebar_data("download" in g.permissions)

    @app.template_global()
    def video_redirects():
        """Resolve saved and historical links in the browser without uploading those lists."""
        return dict(database().execute("""
            SELECT m.source_id, m.kept_id FROM video_merges m JOIN videos v ON v.id = m.kept_id
            WHERE ? OR v.original IS NOT NULL
        """, ("download" in g.permissions,)))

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

    @app.get("/")
    def home():
        if query := request.args.get("q", "").strip():
            if match := SHORT_URL.fullmatch(query):
                return redirect(url_for("playback.shorts", video_id=match[1]))
            return results(query)
        channel = request.args.get("channel", "").strip()
        allow_download = "download" in g.permissions
        if channel:
            source = database().execute("""
                SELECT id, page_id, mode FROM channel_sources
                WHERE (id = :key OR handle = :key COLLATE NOCASE) AND
                      (:download OR page_id IN (SELECT page_id FROM local_channel_pages))
                ORDER BY id = :key DESC LIMIT 1
            """, {"key": channel, "download": allow_download}).fetchone()
            if source and source["mode"]:
                args = request.args.copy()
                args["channel"] = source["page_id"]
                if source["mode"] == "tabs":
                    # A saved tab link may predate another group merge.
                    selected = args.get("source")
                    if not selected or not database().execute("""
                        SELECT 1 FROM channel_merges WHERE source_id = ? AND kept_id = ?
                    """, (selected, source["page_id"])).fetchone():
                        args["source"] = source["id"]
                else:
                    args.pop("source", None)
                return redirect(url_for("home") + "?" + urlencode(list(args.items(multi=True))))
        data = home_data(allow_download=allow_download, channel=channel, feed=request.args.get("feed"))
        filtered = data.pop("filtered")
        return render_template("home.html", data=data, filtered=filtered)

    @app.get("/library/choices")
    def choices():
        if "watch" not in g.permissions:
            abort(403)
        return {"videos": list(library_choices("download" in g.permissions))}

    @app.get("/library/recommendations")
    def home_recommendations():
        """Supply Home comparisons on demand without sending browser history to the server."""
        if "watch" not in g.permissions:
            abort(403)
        settings = scoring_settings()
        videos = [] if settings["weights"]["random"] else home_data(allow_download="download" in g.permissions)["videos"]
        return {"user": g.user["id"], "videos": videos, **settings}

    @app.get("/watch")
    def watch():
        sync_library()
        if "nv" in request.args:
            video_id = "nv:" + request.args["nv"]
        elif "v" in request.args:
            video_id = request.args["v"]
            if match := SHORT_URL.fullmatch(video_id.strip()):
                return redirect(url_for("playback.shorts", video_id=match[1]))
            if not YOUTUBE_ID.fullmatch(video_id) and NICO_ID.fullmatch(video_id):
                video_id = "nv:" + video_id
        else:
            video_id = first_video()
        if video_id is None:
            return render_template("empty.html", data={"videos": []})
        kept = canonical_id(database(), video_id)
        if kept != video_id:
            args = request.args.copy()
            args.pop("nv", None)
            args["v"] = kept
            return redirect(url_for("watch") + "?" + urlencode(list(args.items(multi=True))))
        folder = checked_folder(video_id)
        if folder.is_dir():
            index_download(folder)
        can_download = "download" in g.permissions
        as_json = request.accept_mimetypes.best == "application/json"
        clip = shared_clip(video_id, request.args["clip"]) if "clip" in request.args else None
        data = watch_data(video_id, allow_download=can_download, allow_comments="comments" in g.permissions,
                          player_only=as_json and request.args.get("player") == "1",
                          short=as_json and request.args.get("short") == "1")
        if not data:
            return render_template("denied.html", message="You can only watch videos already in the library."), 403
        complete = data["video"]["local"] and data["has_info"]
        image = data["video"]["thumbnail"]
        data["needs_thumbnail"] = can_download and complete and (not image or image.endswith(".poster.webp"))
        if as_json:
            return {"user": g.user["id"], **data}
        if clip:
            data["clip"] = clip
        data["playlist"] = playlist_playback(request.args.get("list"), video_id)
        return render_template("watch.html", data=data,
                               download_id=video_id if can_download and not complete else None)

    def require_local_video(video_id):
        if not database().execute("SELECT 1 FROM videos WHERE id = ? AND original IS NOT NULL", (video_id,)).fetchone():
            abort(404)

    @app.get("/watch/<video_id>/sponsors")
    def sponsors(video_id):
        if "watch" not in g.permissions:
            abort(403)
        if not YOUTUBE_ID.fullmatch(video_id):
            abort(404)
        require_local_video(video_id)
        segments = sponsor_segments(video_id)
        if segments is None:
            return {"error": "SponsorBlock unavailable."}, 502
        return {"segments": segments}

    @app.get("/watch/<video_id>/chat")
    def chat_replay(video_id):
        if not {"watch", "comments"} <= g.permissions:
            abort(403)
        start = request.args.get("start", type=int) if "start" in request.args else 0
        if start is None or not 0 <= start < 2**31:
            abort(400)
        require_local_video(video_id)
        # Bound each second separately so a busy moment doesn't cut off the rest of the page.
        rows = database().execute("""
            SELECT playback_time, substr(text, 1, 512) FROM (
                SELECT *, row_number() OVER (
                    PARTITION BY CAST(playback_time AS INTEGER) ORDER BY playback_time, position
                ) AS ordinal
                FROM chat_replay WHERE video_id = ? AND playback_time >= ? AND playback_time < ?
            ) WHERE ordinal <= 64 ORDER BY playback_time, position
        """, (video_id, start, start + 120))
        return {"user": g.user["id"], "messages": [tuple(row) for row in rows]}

    @app.post("/watch/download/<video_id>")
    def download_video(video_id):
        if "download" not in g.permissions or request.headers.get("X-MyTube") != "watch":
            abort(403)
        if watch_cached(checked_folder(video_id)):
            return "", 204
        return submit("watch", video_id=video_id)

    @app.post("/watch/<video_id>/<asset>")
    def update_asset(video_id, asset):
        if "download" not in g.permissions:
            abort(403)
        folder = checked_folder(video_id)
        if asset == "metadata":
            return submit("metadata", video_id=video_id, update=True)
        if not database().execute("SELECT 1 FROM videos WHERE id = ?", (video_id,)).fetchone():
            abort(404)
        if asset == "comments":
            if "comments" not in g.permissions:
                abort(403)
            return submit("comments", video_id=video_id)
        if asset == "thumbnail":
            if thumbnail_cached(video_id):
                return "", 204
            return submit("thumbnail", video_id=video_id)
        if asset in ("subtitles", "dub"):
            language = request.form.get("language", "").strip()
            if not valid_language(language):
                return {"error": "Use a language code such as en or pt-BR."}, 400
            if track_cached(folder, asset, language):
                index_download(folder)
                return "", 204
            return submit(asset, video_id=video_id, track_type=asset, language=language)
        abort(404)

    @app.get("/media/<video_id>/preview")
    @app.get("/media/<video_id>/<filename>")
    def media(video_id, filename=None):
        folder = checked_folder(video_id)
        if filename is None:
            filename = preview_filename(video_id)
            if not filename:
                abort(404)
        asset = public_asset(folder.parent, video_id, filename)
        if asset is None:
            abort(404)
        return send_from_directory(asset.parent, asset.name, conditional=True)

    return app


if __name__ == "__main__":
    create_app().run()

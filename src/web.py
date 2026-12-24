"""Thin website adapters for HTML, deep links and pre-v1 clients."""

from urllib.parse import urlencode

from flask import abort, g, redirect, render_template, request, url_for

from .accounts import FormError, database
from .admin import admin
from .api.access import settings
from .api.views import channel_destination, choices_data, home_comparison, video_redirects, watch_view
from .auth import auth
from .channels import channels
from .download import request_video
from .duplicates import report_channel, report_duplicate
from .jobs import jobs, submit
from .library import canonical_id, first_video, home_data, sidebar_data, sync_library
from .notifications import notifications
from .playback import chat_messages, playback, serve_media
from .playlists import playlists
from .recommendations import recommendations
from .search import results, search
from .sources import NICO_ID, SHORT_URL, YOUTUBE_ID
from .sponsorblock import sponsor_segments


def init_website(app):
    app.register_blueprint(settings)
    app.register_blueprint(recommendations)
    app.register_blueprint(jobs)
    app.register_blueprint(notifications)
    app.add_url_rule("/api/docs", "api.docs", lambda: render_template("api-docs.html"))
    app.register_blueprint(auth)
    app.register_blueprint(admin)
    app.register_blueprint(channels)
    app.register_blueprint(playlists)
    app.register_blueprint(playback)
    app.register_blueprint(search)
    app.post("/duplicates")(report_duplicate)
    app.post("/duplicates/channels")(report_channel)

    app.add_template_global(video_redirects)

    @app.template_global()
    def sidebar_channels():
        return sidebar_data("download" in g.permissions)

    @app.get("/")
    def home():
        if query := request.args.get("q", "").strip():
            if match := SHORT_URL.fullmatch(query):
                return redirect(url_for("playback.shorts", video_id=match[1]))
            return results(query)
        channel = request.args.get("channel", "").strip()
        allow_download = "download" in g.permissions
        page, source = channel_destination(channel, request.args.get("source"))
        if page != channel:
            args = request.args.copy()
            args["channel"] = page
            if source:
                args["source"] = source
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
        return choices_data()

    @app.get("/library/recommendations")
    def home_recommendations():
        """Supply Home comparisons on demand without sending browser history to the server."""
        if "watch" not in g.permissions:
            abort(403)
        return home_comparison()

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
        as_json = request.accept_mimetypes.best == "application/json"
        mode = "player" if request.args.get("player") == "1" else "short" if request.args.get("short") == "1" else "full"
        data = watch_view(video_id, mode if as_json else "full")
        if not data:
            return render_template("denied.html", message="You can only watch videos already in the library."), 403
        if as_json:
            return {"user": g.user["id"], **data}
        return render_template("watch.html", data=data, download_id=video_id if data["needs_download"] else None)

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
        rows = chat_messages(video_id, start)
        return {"user": g.user["id"], "messages": [tuple(row) for row in rows]}

    @app.post("/watch/download/<video_id>")
    def download_video(video_id):
        if "download" not in g.permissions or request.headers.get("X-MyTube") != "watch":
            abort(403)
        return request_video(video_id, "watch", "", submit) or ("", 204)

    @app.post("/watch/<video_id>/<asset>")
    def update_asset(video_id, asset):
        if "download" not in g.permissions:
            abort(403)
        if asset == "watch":
            abort(404)
        try:
            return request_video(video_id, asset, request.form.get("language", "").strip(), submit) or ("", 204)
        except FormError as exc:
            return {"error": str(exc)}, 400

    @app.get("/media/<video_id>/preview")
    @app.get("/media/<video_id>/<filename>")
    def media(video_id, filename=None):
        return serve_media(video_id, filename)

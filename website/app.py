"""Run the MyTube browser client with a local or remote API."""

import logging
import os
from pathlib import Path
import secrets
from tempfile import NamedTemporaryFile

from flask import Flask, g, render_template, request
from werkzeug.exceptions import HTTPException

from .client import FormError, Unavailable, api_root, close_http_client, http_request
from .gateway import gateway
from .routes import accounts, admin, browse, downloads, playlists, recommendations


def signing_key(directory):
    """Persist a website-only secret across local restarts."""
    path = Path(directory) / "website.key"
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    if not path.exists():
        # Publish only a complete key, even if several workers start together.
        with NamedTemporaryFile(dir=path.parent) as f:
            f.write(secrets.token_bytes(32))
            f.flush()
            try:
                os.link(f.name, path)
            except FileExistsError:
                pass
    key = path.read_bytes()
    if len(key) != 32:
        raise RuntimeError("Invalid MyTube website signing key")
    return key


def redact_query(record):
    message = record.getMessage()
    if "/api/v1/" in message and "?" in message:
        record.msg = message.partition("?")[0] + " [query omitted]"
        record.args = ()
    return True


def create_app(config=None):
    app = Flask(__name__, instance_path=str(Path(__file__).resolve().parent / "instance"))
    app.config.from_mapping(
        API_URL=os.environ.get("MYTUBE_API_URL", "http://127.0.0.1:5001"),
        SECRET_KEY=os.environ.get("MYTUBE_WEB_SECRET"),
        SESSION_COOKIE_NAME="mytube", SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("MYTUBE_SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.config.update(config or {})
    app.config["API_URL"] = api_root(app.config["API_URL"])
    app.secret_key = app.secret_key or signing_key(app.instance_path)
    app.extensions["api_transport"] = http_request
    app.teardown_request(close_http_client)
    logging.getLogger("werkzeug").addFilter(redact_query)

    for blueprint in (gateway, accounts.auth, accounts.api_settings, admin.admin, browse.playback,
                      browse.search, downloads.jobs, downloads.channels, playlists.playlists,
                      recommendations.recommendations):
        app.register_blueprint(blueprint)
    browse.init_app(app)
    downloads.init_app(app)

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith("/api/v1/"):
            return {"error": {"code": error.name.lower().replace(" ", "_"), "message": error.name}}, error.code
        return error

    @app.errorhandler(FormError)
    def invalid_input(error):
        return {"error": str(error)}, 400

    @app.errorhandler(Unavailable)
    def offline(error):
        message = "Couldn’t reach the MyTube API. Check the server and try again."
        if request.path.startswith("/api/v1/"):
            return {"error": {"code": "service_unavailable", "message": message}}, 503
        return render_template("offline.html", message=message), 503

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
    create_app().run(port=5000)

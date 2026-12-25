"""Optional LAN measurements shared by the two Flask development servers."""

import logging
from pathlib import Path
import re
import secrets
import time

from flask import Response, has_request_context, request
from werkzeug.datastructures import Headers

from launcher import diagnostic_log


ROOT = Path(__file__).parent
PROBES = ("/api/v1/info", "/diagnostics/download")
RESOURCES = {
    "/diagnostics": ("page", "text/html", (ROOT / "index.html").read_bytes()),
    "/diagnostics/style.css": ("style", "text/css", (ROOT / "style.css").read_bytes()),
    "/diagnostics/check.js": ("script", "text/javascript", (ROOT / "check.js").read_bytes()),
    "/diagnostics/download": ("download", "application/octet-stream", bytes(1_000_000)),
}


def resource(method, mimetype, data):
    if method in ("GET", "HEAD"):
        response = Response(data, mimetype=mimetype)
    else:
        response = Response(status=405, headers={"Allow": "GET, HEAD"})
    response.cache_control.no_store = True
    response.headers.update({
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                                   "connect-src 'self'; img-src data:; base-uri 'none'; frame-ancestors 'none'",
    })
    return response


def instrument(app, port):
    original = app.wsgi_app

    def arrived(environ, endpoint):
        # Only log registered route names. Even a path without a query can identify a viewer.
        source = "host" if environ.get("REMOTE_ADDR") == "127.0.0.1" else "LAN"
        method = environ["REQUEST_METHOD"]
        if method not in ("GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            method = "OTHER"
        label = f"id={environ['mytube.id']} {source} {method} {endpoint}"
        environ["mytube.label"] = label
        diagnostic_log(port, f"{label} start")

    @app.url_value_preprocessor
    def before_authentication(endpoint, values):
        arrived(request.environ, endpoint or "unmatched")

    def measured(environ, start_response):
        started = time.monotonic()
        path = environ["PATH_INFO"]
        # The diagnostic page can match a timed-out check even if no headers made it back.
        probe = environ.get("HTTP_X_MYTUBE_PROBE", "") if path in PROBES else ""
        key = probe if re.fullmatch("[0-9a-f]{8}", probe) else secrets.token_hex(4)
        environ["mytube.id"] = key
        status, app_ms, expected, sent = 0, None, None, 0

        def headers_ready(status_line, headers, exc_info=None):
            nonlocal status, app_ms, expected
            app_ms = (time.monotonic() - started) * 1000
            status = int(status_line.split()[0])
            if environ["REQUEST_METHOD"] != "HEAD" and status not in (204, 304):
                expected = Headers(headers).get("Content-Length", type=int)
            if path in PROBES:
                headers.append(("Server-Timing", f"app;dur={app_ms:.1f}"))
                headers.append(("X-MyTube-Request-Id", key))
            return start_response(status_line, headers, exc_info)

        # Keep the fixed test resources independent of sign-in, the database and the gateway.
        service = original
        if path == "/diagnostics/":
            path = "/diagnostics"
        if path in RESOURCES:
            name, mimetype, data = RESOURCES[path]
            arrived(environ, "diagnostics." + name)
            service = resource(environ["REQUEST_METHOD"], mimetype, data)

        result = "FAILED"
        try:
            chunks = service(environ, headers_ready)
            result = "INTERRUPTED"
            try:
                for chunk in chunks:
                    yield chunk
                    # Werkzeug resumes iteration after writing each chunk to its socket.
                    sent += len(chunk)
            finally:
                if hasattr(chunks, "close"):
                    chunks.close()
            if expected is None or sent == expected:
                result = "FAILED" if status >= 400 else "SLOW" if app_ms >= 1000 else "OK"
        finally:
            total_ms = (time.monotonic() - started) * 1000
            label = environ.get("mytube.label", f"id={key}")
            ready = "-" if app_ms is None else f"{app_ms:.1f}"
            diagnostic_log(port, f"{label} {result} status={status} app_ms={ready} "
                                 f"total_ms={total_ms:.1f} bytes={sent}")

    app.wsgi_app = measured


def create_app(port):
    """Loaded by the launcher in the selected service's environment and working directory."""
    if port == 5001:
        from backend.app import create_api_app as factory
    elif port == 5000:
        from website.app import create_app as factory
    else:
        raise ValueError("Unknown MyTube service")
    app = factory()
    # Replace raw request lines and per-request tracebacks in this diagnostics process only.
    logging.getLogger("werkzeug").disabled = True
    app.logger.addFilter(lambda record: not has_request_context())
    instrument(app, port)
    return app

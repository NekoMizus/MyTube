"""The website's only interface to MyTube data is HTTP API v1."""

from http import HTTPStatus
from urllib.parse import quote, urlencode, urlsplit

from flask import Response, abort, current_app, g, session
import requests

# Explicit allowlists keep the two servers' cookies, hop-by-hop headers and
# internal host names out of each other's requests and responses.
RANGE_HEADERS = ("Range", "If-Range", "If-None-Match", "If-Modified-Since", "If-Match", "If-Unmodified-Since")
RESPONSE_HEADERS = (
    "Content-Type", "Content-Length", "Content-Range", "Content-Disposition", "Accept-Ranges",
    "ETag", "Last-Modified", "Location", "Retry-After", "Allow", "WWW-Authenticate", "Vary",
    "Access-Control-Allow-Origin", "Access-Control-Allow-Methods", "Access-Control-Allow-Headers",
    "Access-Control-Expose-Headers",
)


class Unavailable(Exception):
    """The API could not return a usable response."""


class FormError(ValueError):
    """A validation message safe to display inside an escaped template."""


def api_root(value):
    """Validate the server address once, before sending any credentials."""
    url = urlsplit(value)
    local = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
    if (not url.hostname or url.username is not None or url.port == 0 or url.netloc.endswith(":")
            or not value.isprintable() or " " in value or "\\" in value or "?" in value or "#" in value
            or url.path.rstrip("/") not in ("", "/api/v1") or (url.scheme != "https" and not local)):
        raise ValueError("Use a MyTube HTTPS origin or loopback HTTP for MYTUBE_API_URL.")
    return f"{url.scheme}://{url.netloc}/api/v1"


def segment(value):
    """Encode one ID. Never interpret an ID as an API path or a relative URL."""
    value = str(value)
    if value in ("", ".", "..") or "/" in value or "\\" in value:
        abort(404)
    return quote(value, safe=":@")


def close_http_client(error):
    client = g.pop("http_client", None)
    if client is not None:
        client.close()


def http_request(method, url, headers, body, stream):
    """Reuse connections only within a single incoming request."""
    if "http_client" not in g:
        g.http_client = requests.Session()
        g.http_client.trust_env = False  # Never replace a credential with .netrc.
    client = g.http_client
    client.cookies.clear()
    source = client.request(method, url, headers=headers, data=body, stream=stream,
                            timeout=(5, 90), allow_redirects=False)
    if stream:
        result = Response(source.iter_content(64 * 1024), status=source.status_code)
        # Close the upstream even if the viewer seeks before finishing a range.
        result.call_on_close(source.close)
    else:
        try:
            result = Response(source.content, status=source.status_code)
        finally:
            source.close()
    for key in RESPONSE_HEADERS:
        if key in source.headers:
            result.headers[key] = source.headers[key]
    return result


def send(method, path, *, query="", headers=None, body=None, stream=False, browser=True):
    """Send to the configured origin only. A write is never retried."""
    url = current_app.config["API_URL"] + path
    if query:
        url += "?" + query
    forwarded = {"Accept-Encoding": "identity", **(headers or {})}
    if browser:
        if token := session.get("sid"):
            forwarded["Authorization"] = "Bearer " + token
        forwarded["Prefer"] = "media=website"
    try:
        response = current_app.extensions["api_transport"](method, url, forwarded, body, stream)
    except requests.RequestException:
        raise Unavailable from None
    # A redirect or an HTML sign-in page from a misconfigured host must never
    # be followed or served as part of the website.
    if (300 <= response.status_code < 400 and response.status_code != 304
            or response.mimetype == "text/html" and method != "OPTIONS" and response.status_code not in (204, 304)):
        response.close()
        raise Unavailable
    if browser and response.status_code == 401 and path not in ("/auth/login", "/auth/signup"):
        session.clear()
    return response


def read_json(response):
    try:
        data = response.get_json(silent=True)
    except (ValueError, RecursionError):
        raise Unavailable from None
    if not isinstance(data, dict):
        raise Unavailable
    return data


def call(path, *, method="GET", params=None, data=None, allow=()):
    """Convert API errors to browser status codes or form validation messages."""
    headers = {}
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = current_app.json.dumps(data).encode()
    response = send(method, path, query=urlencode(params or {}, doseq=True), headers=headers, body=body)
    status = response.status_code
    if status == 204 or status in allow:
        return None
    if status >= 500:
        raise Unavailable
    value = read_json(response)
    if status >= 400:
        error = value.get("error")
        if not isinstance(error, dict) or not isinstance(error.get("message"), str):
            raise Unavailable
        message = error["message"]
        if status == 400 and message != HTTPStatus.BAD_REQUEST.phrase:
            raise FormError(message)
        if status == 429:
            if path == "/downloads":
                result = current_app.json.response(error=message)
                result.status_code = status
                result.headers["Retry-After"] = response.headers.get("Retry-After", "60")
                abort(result)
            abort(Response("Too many attempts. Try again in a minute.", 429,
                           {"Retry-After": response.headers.get("Retry-After", "60")}))
        abort(status)
    return value


def collection(path, **params):
    """Reassemble a complete list for pages that previously displayed all rows."""
    result = call(path, params={**params, "limit": 100})
    page = result
    while page["pagination"]["more"]:
        if not page["items"]:
            raise Unavailable
        page = call(path, params={**params, "limit": 100, "offset": len(result["items"])})
        result["items"].extend(page["items"])
    return result

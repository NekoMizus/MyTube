"""Private Netscape cookie file shared by the server's download providers."""

from io import StringIO
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from flask import current_app
from yt_dlp.cookies import YoutubeDLCookieJar

from .accounts import FormError

MAX_UPLOAD = 512 * 1024
INVALID = "Choose a Netscape cookies.txt file with at least one cookie."


def cookie_path():
    return Path(current_app.config["DOWNLOADER_COOKIES"])


def validate(contents):
    # yt-dlp warns with the entire offending line when it skips malformed rows.
    lines = contents.split("\n")
    if lines[0] not in ("# Netscape HTTP Cookie File", "# HTTP Cookie File"):
        raise FormError(INVALID)
    found = False
    for line in lines[1:]:
        if not line.strip() or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        fields = line.removeprefix("#HttpOnly_").split("\t")
        if len(fields) != 7 or re.search(r"[\x00-\x1f\x7f]", "".join(fields)):
            raise FormError(INVALID)
        domain, subdomains, path, secure, expires, name, value = fields
        if (not re.fullmatch(r"\.?[\w-]+(?:\.[\w-]+)*", domain)
                or subdomains != ("TRUE" if domain.startswith(".") else "FALSE")
                or not path.startswith("/") or secure not in ("TRUE", "FALSE")
                or (expires and not re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]+)?", expires))
                or not (name or value)):
            raise FormError(INVALID)
        found = True
    if not found:
        raise FormError(INVALID)


def save_cookies(contents):
    if len(contents.encode("utf-8")) > MAX_UPLOAD:
        raise FormError("Choose a cookie file up to 512 KiB.")
    contents = contents.removeprefix("\ufeff").replace("\r\n", "\n")
    validate(contents)
    path = cookie_path()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    handle = NamedTemporaryFile(dir=path.parent, delete=False)
    staging = Path(handle.name)
    try:
        with handle:
            handle.write(contents.encode("utf-8"))
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def cookie_text():
    try:
        contents = cookie_path().read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return ""
    validate(contents)
    return contents


def cookie_options():
    # yt-dlp saves the jar on close. Never write back over a newer upload.
    contents = cookie_text()
    return {"cookiefile": StringIO(contents)} if contents else {}


def cookie_header(url):
    contents = cookie_text()
    if contents:
        jar = YoutubeDLCookieJar(StringIO(contents))
        jar.load()
        return jar.get_cookie_header(url)

"""Run a single yt-dlp task with a private, in-memory cookie jar."""

from io import StringIO
import json
import math
from pathlib import Path
import sys
from time import monotonic

from yt_dlp import YoutubeDL, parse_options
from yt_dlp.networking.exceptions import HTTPError

if __package__:
    from .pacing import SourceBusy
else:
    from pacing import SourceBusy


def strip_cookies(value):
    if isinstance(value, dict):
        # yt-dlp can attach scoped cookies to individual formats in .info.json.
        value.pop("cookies", None)
        value.pop("Cookie", None)
        value.pop("cookie", None)
        for item in value.values():
            strip_cookies(item)
    elif isinstance(value, list):
        for item in value:
            strip_cookies(item)


class Download(YoutubeDL):
    busy = None

    def urlopen(self, req):
        if self.busy:
            raise self.busy
        try:
            return super().urlopen(req)
        except HTTPError as exc:
            if exc.status not in (429, 503):
                raise
            retry = exc.response.headers.get("Retry-After", "")
            exc.close()
            # Otherwise yt-dlp can return an empty playlist and trigger provider fallback.
            self.params["ignoreerrors"] = False
            self.busy = SourceBusy(retry)
            raise self.busy from exc

    @staticmethod
    def sanitize_info(info_dict, remove_private_keys=False):
        result = YoutubeDL.sanitize_info(info_dict, remove_private_keys)
        strip_cookies(result)
        return result


def transfer_hooks(ydl, path):
    """Pass only numeric transfer stats and fixed stage names out of the worker."""
    last = 0

    def write(stage, **metrics):
        temporary = path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(dict(stage=stage, **metrics)), encoding="utf-8")
            temporary.replace(path)
        except OSError:
            pass  # A progress display should never interrupt a download.

    def transfer(event):
        nonlocal last
        now = monotonic()
        if event["status"] != "downloading" or now - last < 0.5:
            return
        last = now
        info = event.get("info_dict") or {}
        stage = "Downloading audio" if info.get("vcodec") == "none" else "Downloading video"
        fields = ("downloaded_bytes", "total_bytes", "total_bytes_estimate", "speed", "eta")
        write(stage, **{key: int(value) for key in fields if isinstance(value := event.get(key), (float, int))
                        and math.isfinite(value) and 0 <= value < 2**53})

    def processing(event):
        if event["status"] == "started" and event.get("postprocessor") == "Merger":
            write("Merging video and audio")

    ydl.add_progress_hook(transfer)
    ydl.add_postprocessor_hook(processing)


def run(extractor=None):
    parsed = parse_options(sys.argv[1:])
    cookies = b"" if sys.stdin.isatty() else sys.stdin.buffer.read()
    if cookies:
        parsed.ydl_opts["cookiefile"] = StringIO(cookies.decode("utf-8"))
    with Download(parsed.ydl_opts, auto_init=extractor is None) as ydl:
        path = Path("transfer.json")
        if path.is_file():
            transfer_hooks(ydl, path)
        if extractor:
            ydl.add_info_extractor(extractor())
        try:
            sys.exit(ydl.download(parsed.urls))
        except SourceBusy:
            sys.exit(1)
        finally:
            if ydl.busy:
                Path("retry-after").write_text(str(math.ceil(ydl.busy.delay)), encoding="utf-8")


if __name__ == "__main__":
    run()

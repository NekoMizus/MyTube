"""Run a single yt-dlp task with a private, in-memory cookie jar."""

from io import StringIO
import sys

from yt_dlp import YoutubeDL, parse_options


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
    @staticmethod
    def sanitize_info(info_dict, remove_private_keys=False):
        result = YoutubeDL.sanitize_info(info_dict, remove_private_keys)
        strip_cookies(result)
        return result


def run(extractor=None):
    parsed = parse_options(sys.argv[1:])
    cookies = b"" if sys.stdin.isatty() else sys.stdin.buffer.read()
    if cookies:
        parsed.ydl_opts["cookiefile"] = StringIO(cookies.decode("utf-8"))
    with Download(parsed.ydl_opts, auto_init=extractor is None) as ydl:
        if extractor:
            ydl.add_info_extractor(extractor())
        sys.exit(ydl.download(parsed.urls))


if __name__ == "__main__":
    run()

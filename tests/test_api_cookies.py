from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
from unittest.mock import patch

from yt_dlp import YoutubeDL

from api_support import SessionTest
from backend import nico_channels
from backend.download import extract
from backend.providers import listing_options, youtube_js
from backend.search import youtube_search
from backend.yt_worker import Download, run, transfer_hooks

COOKIES = ("# Netscape HTTP Cookie File\n"
           "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tyoutube-secret\n"
           ".nicovideo.jp\tTRUE\t/\tTRUE\t0\tuser_session\tnico-secret\n"
           ".youtube.com\tTRUE\t/\tTRUE\t100\tOLD\texpired\n")


class DownloaderCookiesTest(SessionTest):
    path = "/admin/downloader/cookies"

    def setUp(self):
        super().setUp()
        self.file = self.app.config["DOWNLOADER_COOKIES"]

    def upload(self, text=COOKIES):
        return self.send(self.path, {"contents": text}, "PUT")

    def test_private_upload_and_removal(self):
        self.assertFalse(self.get("/admin/downloader").json["has_cookies"])
        self.assertEqual(self.upload(COOKIES.replace("\n", "\r\n")).status_code, 204)
        self.assertEqual(self.file.read_bytes(), COOKIES.encode())
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.file.parent.stat().st_mode & 0o777, 0o700)
        result = self.get("/admin/downloader")
        self.assertTrue(result.json["has_cookies"])
        self.assertNotIn("youtube-secret", result.text)
        self.assertNotIn("youtube-secret", self.get("/admin/logs").text)
        self.assertNotIn(b"youtube-secret", self.db_path.read_bytes())
        self.assertEqual(self.send(self.path, method="DELETE").status_code, 204)
        self.assertFalse(self.file.exists())
        self.assertFalse(self.get("/admin/downloader").json["has_cookies"])

    def test_invalid_or_failed_replacement_keeps_old_file(self):
        self.assertEqual(self.upload().status_code, 204)
        for invalid in (None, "", "[]", "# HTTP Cookie File\n", COOKIES + "bad-secret\n",
                        COOKIES.replace("TRUE", "invalid"), COOKIES + "#" * (512 * 1024)):
            result = self.upload(invalid)
            self.assertEqual(result.status_code, 400)
            self.assertNotIn("secret", result.text)
        with patch("pathlib.Path.replace", side_effect=PermissionError):
            self.assertEqual(self.upload(COOKIES.replace("secret", "replacement")).status_code, 500)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        self.assertEqual(self.file.read_text(), COOKIES)

    def test_disk_file_is_used_on_each_request_without_writeback(self):
        with self.app.app_context(), patch("backend.download.subprocess.run") as run:
            folder = self.root / "yt11111111111"
            extract(self.root.parent, folder, "video")
            self.assertEqual(run.call_args.kwargs["input"], b"")
            self.assertIsNone(listing_options("channel", videos=True).get("cookiefile"))
            self.file.parent.mkdir()
            self.file.write_text(COOKIES)
            for target, kind in ((folder, "video"), (folder, "watch"), (self.root / "nvsm9", "nico-comments")):
                extract(self.root.parent, target, kind)
                self.assertNotIn("secret", str(run.call_args.args))
                self.assertEqual(run.call_args.kwargs["input"], COOKIES.encode())
            for kind in ("channel", "shorts", "playlist"):
                with YoutubeDL(listing_options(kind, videos=True), auto_init=False) as ydl:
                    self.assertEqual(ydl.cookiejar.get_cookie_header("https://www.youtube.com/"), "SID=youtube-secret")
            with patch("backend.search.YoutubeDL") as search:
                search.return_value.__enter__.return_value.extract_info.return_value = {"entries": []}
                youtube_search("test")
                self.assertEqual(search.call_args.args[0]["cookiefile"].read(), COOKIES)
            self.assertEqual(self.file.read_text(), COOKIES)
            self.file.unlink()
            self.assertIsNone(listing_options("playlist", videos=True).get("cookiefile"))

    def test_other_providers_use_only_matching_cookies(self):
        self.assertEqual(self.upload().status_code, 204)
        self.app.config["NODE"] = "node"

        def node(command, *, cwd, input, **kwargs):
            self.assertNotIn("secret", str(command))
            self.assertEqual(json.loads(input), {"cookie": "SID=youtube-secret", "query": "cats"})
            (Path(cwd) / "metadata.json").write_text("{}")

        with self.app.app_context(), patch("backend.providers.subprocess.run", side_effect=node):
            youtube_js("search", "cats", "videos")
            with patch("backend.nico_channels.requests.get") as fetch:
                fetch.return_value.json.return_value = {"data": {}}
                nico_channels.api("v2/search/video")
                self.assertEqual(fetch.call_args.kwargs["headers"]["Cookie"], "user_session=nico-secret")

    def test_transfer_stats_exclude_private_extractor_details(self):
        output = self.root.parent / "transfer.json"
        with patch("backend.yt_worker.Download") as worker:
            transfer_hooks(worker, output)
            hook = worker.add_progress_hook.call_args.args[0]
            hook({"status": "downloading", "info_dict": {"vcodec": "none", "url": "secret"},
                  "downloaded_bytes": 1000, "total_bytes_estimate": 3000, "speed": 200.5,
                  "eta": float("nan"), "filename": "private"})
            self.assertEqual(json.loads(output.read_text()), {
                "stage": "Downloading audio", "downloaded_bytes": 1000, "total_bytes_estimate": 3000, "speed": 200})
            worker.add_postprocessor_hook.call_args.args[0]({"status": "started", "postprocessor": "Merger"})
            self.assertEqual(json.loads(output.read_text()), {"stage": "Merging video and audio"})

    def test_worker_uses_stdin_and_strips_cookies_only_from_saved_metadata(self):
        def download(ydl, urls):
            cookie = ydl.cookiejar.get_cookie_header(urls[0])
            self.assertEqual(cookie, "SID=youtube-secret")
            data = {"title": "demo", "formats": [{"cookies": cookie, "http_headers": {"Cookie": cookie}}]}
            self.assertNotIn("secret", json.dumps(ydl.sanitize_info(data, True)))
            self.assertEqual(data["formats"][0]["cookies"], cookie)
            return 0

        args = ["yt_worker.py", "--ignore-config", "--no-plugin-dirs", "https://www.youtube.com/"]
        with TextIOWrapper(BytesIO(COOKIES.encode())) as stdin, patch("sys.stdin", stdin), patch("sys.argv", args):
            with patch.object(Download, "download", download), self.assertRaises(SystemExit) as exit_code:
                run()
            self.assertEqual(exit_code.exception.code, 0)

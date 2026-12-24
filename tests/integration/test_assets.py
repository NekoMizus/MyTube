from pathlib import Path
import subprocess
from unittest.mock import patch

from yt_dlp import parse_options

from backend.nico import NicoVideoIE
from support import SignedInTest, post, signup
from test_channels import page_data


class AssetTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.key = "11111111111"
        self.folder = self.root / ("yt" + self.key)
        self.folder.mkdir()
        self.base = self.folder / self.folder.name
        self.base.with_suffix(".mp4").write_bytes(b"movie")
        self.base.with_suffix(".info.json").write_text('{"title":"Original"}')
        self.url = f"/watch/{self.key}/"
        self.client.get("/watch")

    @patch("subprocess.run")
    def test_optional_assets_are_separate_cached_and_language_checked(self, run):
        def fetch(command, cwd, stdout, **kwargs):
            options = parse_options(command[3:]).ydl_opts
            self.assertFalse(options["writeinfojson"])
            if options["getcomments"]:
                self.assertTrue(options["skip_download"])
                stdout.write(b'[{"id":"one","text":"Example"}]')
                return
            stage = Path(cwd) / self.folder.name
            stage.mkdir()
            if options["writesubtitles"]:
                self.assertTrue(options["skip_download"])
                self.assertEqual(options["subtitleslangs"], ["pt-BR"])
                (stage / (self.folder.name + ".pt-BR.vtt")).write_bytes(b"WEBVTT")
            else:
                self.assertIn("language=es", options["format"])
                (stage / (self.folder.name + ".dub.es.m4a")).write_bytes(b"audio")

        run.side_effect = fetch
        for invalid in ("", "all", "../es", "a/b", "fr|en", "en.*", "x" * 100):
            self.assertEqual(post(self.client, self.url + "dub", language=invalid).status_code, 400)
        self.assertEqual(post(self.client, self.url + "comments").status_code, 204)
        for _ in range(2):
            self.assertEqual(post(self.client, self.url + "subtitles", language="pt-BR").status_code, 204)
            self.assertEqual(post(self.client, self.url + "dub", language="es").status_code, 204)
        self.assertEqual(run.call_count, 3)
        page = page_data(self.client.get("/watch"), "watch")
        self.assertEqual(page["comments"][0]["text"], "Example")
        self.assertEqual(page["tracks"][0]["lang"], "pt-BR")
        self.assertEqual(page["audio"][0]["lang"], "es")
        self.assertEqual(page["video"]["title"], "Original")

    @patch("backend.download.fetch_image", return_value=("image/jpeg", b"image"))
    @patch("subprocess.run")
    def test_thumbnail_only_without_refetching_info(self, run, fetch):
        self.assertTrue(page_data(self.client.get("/watch"), "watch")["needs_thumbnail"])
        for _ in range(2):
            self.assertEqual(post(self.client, self.url + "thumbnail").status_code, 204)
        self.assertFalse(page_data(self.client.get("/watch"), "watch")["needs_thumbnail"])
        fetch.assert_called_once()
        run.assert_not_called()

    @patch("subprocess.run")
    def test_denials_and_failed_refresh(self, run):
        post(self.client, "/settings/signups", signup="open", category=1)
        post(self.client, "/settings/categories/1", name="Members", watch="on", download="on")
        viewer = self.web.test_client()
        signup(viewer, "viewer", "open")
        self.assertEqual(post(viewer, self.url + "comments").status_code, 403)
        self.assertEqual(viewer.post(self.url + "subtitles").status_code, 403)
        run.assert_not_called()
        run.side_effect = subprocess.CalledProcessError(1, ["private"])
        self.assertEqual(post(self.client, self.url + "metadata").status_code, 502)
        self.assertEqual(page_data(self.client.get("/watch"), "watch")["video"]["title"], "Original")

    @patch("subprocess.run")
    def test_nico_video_and_comments_are_namespaced(self, run):
        def fetch(command, cwd, **kwargs):
            self.assertTrue(command[1].endswith("nico.py"))
            self.assertEqual(command[-1], "https://www.nicovideo.jp/watch/sm9")
            opts = parse_options(command[2:]).ydl_opts
            stage = Path(cwd) / "nvsm9"
            stage.mkdir()
            if opts["writesubtitles"]:
                self.assertEqual(opts["subtitleslangs"], ["comments"])
                (stage / "nvsm9.comments.json").write_text('[{"id":"abc","body":"Hello","userId":"bob","vposMs":1234}]')
            else:
                (stage / "nvsm9.mp4").write_bytes(b"video")
                (stage / "nvsm9.info.json").write_text('{"channel_id":"42","title":"Nico video"}')

        run.side_effect = fetch
        self.assertIn("nv:sm9", self.client.get("/watch?nv=sm9").text)
        headers = {"X-CSRF-Token": self.token, "X-MyTube": "watch"}
        self.assertEqual(self.client.post("/watch/download/nv:sm9", headers=headers).status_code, 204)
        self.assertEqual(post(self.client, "/watch/nv:sm9/comments").status_code, 204)
        page = page_data(self.client.get("/watch?v=sm9"), "watch")
        self.assertEqual(page["video"]["channel_id"], "nv:42")
        self.assertEqual(page["comments"][0]["text"], "Hello")
        self.assertEqual(page["comments"][0]["playback_time"], 1.234)
        with self.client.get(page["sources"][0]["url"]) as response:
            self.assertEqual(response.data, b"video")
        with patch.object(NicoVideoIE, "get_param", return_value=None):
            self.assertIsNone(NicoVideoIE()._download_comment_data("sm9", {}))

import json
from pathlib import Path
import subprocess
from threading import Event
import time
import unittest
from unittest.mock import patch

from yt_dlp import parse_options

from support import SignedInTest


class WatchTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.id = "Abc-d_12345"
        self.folder = self.root / ("yt" + self.id)
        self.folder.mkdir()
        self.base = self.folder / self.folder.name
        self.path = f"/media/{self.id}/{self.folder.name}"
        self.video = self.base.with_suffix(".webm")
        self.video.write_bytes(b"0123456789")

    def page(self, path="/watch"):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        start = '<script id="watch-data" type="application/json">'
        return json.loads(html.split(start)[1].split("</script>")[0])

    def write_json(self, extension, data):
        self.base.with_suffix(extension).write_text(json.dumps(data), encoding="utf-8")

    def test_only_watch_renders_the_player(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertNotIn(b"<video", home.data)
        self.assertNotIn(b"watch-data", home.data)
        self.assertIn(b'href="/watch"', home.data)
        self.assertIn(b'<video id="video"', self.client.get("/watch").data)
        self.assertEqual(self.page()["video"]["url"], "/watch?v=" + self.id)

    def test_watch_sidebar_links_open_home_feeds(self):
        html = self.client.get("/watch?v=" + self.id).text
        self.assertIn('id="drawer"', html)
        self.assertIn('<nav id="sidebar"', html)
        sidebar = html.split('<nav id="sidebar"', 1)[1].split("</nav>", 1)[0]
        for feed in ("subscriptions", "history", "saved", "liked", "downloads"):
            self.assertIn(f'href="/?feed={feed}"', sidebar)
        self.assertIn('href="/playlist"', sidebar)

    def test_watch_escapes_text_and_excludes_private_fields(self):
        self.write_json(".info.json", {
            "title": "</script><script>throw 1</script>",
            "formats": [{"url": "private video URL"}],
            "channel": "Example", "fps": 60, "height": 1080,
            "chapters": [{"title": "First", "start_time": 0}],
        })
        self.write_json(".comments.json", [
            {"id": "1", "text": "First!", "author_thumbnail": "https://example.com/private"},
            {"id": "2", "text": "Second!", "parent": "1", "extra": "private"},
        ])
        response = self.client.get("/watch?v=" + self.id)
        self.assertNotIn(b"<script>throw", response.data)
        self.assertNotIn(b"private", response.data)
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        data = self.page()
        self.assertEqual(data["comments"][1]["parent"], "1")
        self.assertEqual(data["video"]["chapters"][0]["title"], "First")
        self.assertEqual(data["video"]["channel"], "Example")

    def test_ranges_and_caption_type(self):
        with self.client.get(self.path + ".webm", headers={"Range": "bytes=2-4"}) as response:
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.data, b"234")
            self.assertEqual(response.headers["Content-Range"], "bytes 2-4/10")
        with self.client.get(self.path + ".webm", headers={"Range": "bytes=11-12"}) as response:
            self.assertEqual(response.status_code, 416)
        self.base.with_suffix(".en.vtt").write_text("WEBVTT\n")
        with self.client.get(self.path + ".en.vtt") as response:
            self.assertEqual(response.mimetype, "text/vtt")

    @patch("backend.app.download")
    def test_preview_serves_the_smallest_local_video_with_range_support(self, download):
        url = f"/media/{self.id}/preview"
        self.client.get("/")
        self.assertEqual(self.web.test_client().get(url).status_code, 401)
        with self.client.get(url, headers={"Range": "bytes=2-4"}) as response:
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.data, b"234")
        self.base.with_suffix(".1080p.webm").write_bytes(b"large")
        self.base.with_suffix(".360p.mp4").write_bytes(b"small")
        self.base.with_suffix(".dub.es.webm").write_bytes(b"audio")
        self.client.get("/watch")
        with self.client.get(url) as response:
            self.assertEqual(response.data, b"small")
            self.assertEqual(response.mimetype, "video/mp4")
        self.assertEqual(self.client.get("/media/11111111111/preview").status_code, 404)
        download.assert_not_called()

    def test_only_playback_assets_are_public(self):
        self.write_json(".info.json", {"url": "secret"})
        self.write_json(".comments.json", [{"id": "test"}])
        self.base.with_suffix(".en.vtt").symlink_to(self.base.with_suffix(".info.json"))
        self.base.with_suffix(".part.webm").write_bytes(b"pending")
        for ext in (".info.json", ".comments.json", ".part.webm", ".en.vtt"):
            with self.subTest(ext=ext):
                self.assertEqual(self.client.get(self.path + ext).status_code, 404)
        for path in ("/watch?v=../app", "/watch?v=0000000000!",
                     "/media/../app.py", "/media/" + self.id + "/%2e%2e%2Fapp.py"):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_selects_local_video_and_tracks(self):
        another = self.root / "yt22222222222"
        another.mkdir()
        (another / (another.name + ".mp4")).write_bytes(b"second video")
        for ext in (".720p.webm", ".en.vtt", ".dub.es.vtt", ".dub.es.m4a"):
            self.base.with_suffix(ext).touch()
        page = self.page("/watch?v=" + self.id)
        self.assertEqual(page["video"]["id"], self.id)
        self.assertEqual(page["sources"][1]["height"], 720)
        self.assertEqual(page["audio"][0]["lang"], "es")
        self.assertEqual({(t["lang"], t["dub"]) for t in page["tracks"]},
                         {("en", False), ("es", True)})
        self.assertEqual(page["related"], [])  # Unrelated local files are not suggestions.
        self.assertEqual(self.page()["video"]["id"], "22222222222")

    def test_no_download_or_incomplete_download(self):
        self.video.unlink()
        self.assertIn(b"No local videos", self.client.get("/watch").data)
        self.video.touch()
        self.base.with_suffix(".info.json").write_text('{"title":')
        data = self.page()
        self.assertEqual(data["comments"], [])
        self.assertEqual(data["video"]["title"], self.id)
        self.assertEqual(data["tracks"], [])

    def download(self, video_id):
        return self.client.post("/watch/download/" + video_id, headers={"X-MyTube": "watch", "X-CSRF-Token": self.token})

    def download_options(self, command):
        # Resolve the real config files without contacting YouTube.
        parsed = parse_options(command[command.index("--ignore-config"):])
        self.assertEqual(parsed.urls, ["https://www.youtube.com/watch?v=" + self.id])
        self.assertTrue(parsed.ydl_opts["noplaylist"])
        self.assertFalse(parsed.ydl_opts["getcomments"])
        return parsed.ydl_opts

    def test_metadata_only_watch_is_readable_before_download(self):
        self.video.unlink()
        self.write_json(".info.json", {"title": "Early title", "description": "Details",
                                     "related": [{"id": "22222222222", "title": "Next"}]})
        self.write_json(".comments.json", [{"id": "one", "text": "Saved comment"}])
        self.base.with_suffix(".webp").write_bytes(b"poster")
        path = "/watch?v=" + self.id
        html = self.client.get(path).text
        self.assertIn('id="player"', html)
        player = html.split('id="player"', 1)[1].split("</section>")[0]
        self.assertIn('id="download"', player)
        self.assertIn("Downloading video…", player)
        self.assertIn('poster="' + self.path + '.webp"', player)
        self.assertNotIn('src=""', player)
        self.assertIn("<h1>Early title</h1>", html)
        data = self.page(path)
        self.assertFalse(data["video"]["local"])
        self.assertEqual(data["sources"], [])
        self.assertEqual(data["comments"][0]["text"], "Saved comment")
        self.assertEqual(data["related"][0]["title"], "Next")

    @patch("subprocess.run")
    def test_first_watch_publishes_details_before_media_and_retries_only_media(self, run):
        self.video.unlink()
        ready, release = Event(), Event()

        def fetch(command, *, cwd, **kwargs):
            stage = Path(cwd) / self.folder.name
            stage.mkdir()
            if run.call_count == 1:
                self.assertIn("--print-to-file", command)
                index = command.index("--print-to-file")
                self.assertTrue(command[index + 1].startswith("before_dl:"))
                (stage / self.video.name).write_bytes(b"partial")
                (stage / (self.base.name + ".info.json")).write_text('{"title":"Ready","url":"private"}')
                (stage / (self.base.name + ".jpg")).write_bytes(b"image")
                (Path(cwd) / "transfer.json").write_text(json.dumps({
                    "stage": "Downloading audio", "downloaded_bytes": 1024, "total_bytes": 4096,
                    "speed": 512, "eta": 6,
                }))
                (Path(cwd) / command[index + 2]).touch()
                ready.set()
                release.wait(5)
                raise subprocess.CalledProcessError(1, command)
            self.assertFalse(self.download_options(command)["writeinfojson"])
            (stage / self.video.name).write_bytes(b"complete")

        run.side_effect = fetch
        headers = {"X-MyTube": "watch", "X-CSRF-Token": self.token, "Prefer": "respond-async"}
        job = self.client.post("/watch/download/" + self.id, headers=headers)
        self.assertEqual(job.status_code, 202)
        try:
            self.assertTrue(ready.wait(2))
            for _ in range(100):
                pending = self.client.get(job.location)
                queue = self.client.get("/settings/queue?rows=1")
                if pending.json.get("has_info") and "25%" in queue.text:
                    break
                time.sleep(.02)
            self.assertEqual(pending.status_code, 202)
            self.assertTrue(pending.json["has_info"])
            self.assertFalse(pending.json["local"])
            self.assertIn("Ready", queue.text)
            self.assertIn("Downloading audio · 25% · 1.0 KiB of 4.0 KiB · 512 B/s · 6s left", queue.text)
            self.assertNotIn("private", queue.text)
            page = self.client.get("/watch?v=" + self.id, headers={"Accept": "application/json"})
            self.assertEqual(page.json["video"]["title"], "Ready")
            self.assertNotIn("private", page.text)
            self.assertEqual(page.json["video"]["thumbnail"], self.path + ".jpg")
            self.assertEqual(self.client.get(self.path + ".webm").status_code, 404)
        finally:
            release.set()
            for _ in range(100):
                if not self.app.extensions["downloads"].busy:
                    break
                time.sleep(.02)
        self.assertEqual(self.client.get(job.location).status_code, 502)
        self.assertNotIn("Downloading audio", self.client.get("/settings/queue").text)
        self.assertEqual(self.page("/watch?v=" + self.id)["video"]["title"], "Ready")
        self.assertEqual(self.download(self.id).status_code, 204)
        self.assertEqual(self.video.read_bytes(), b"complete")
        result = self.client.get("/watch?v=" + self.id + "&player=1", headers={"Accept": "application/json"})
        self.assertEqual(result.json["sources"][0]["url"], self.path + ".webm")
        self.assertNotIn("comments", result.json)
        self.assertNotIn("related", result.json)
        self.assertEqual(run.call_count, 2)

    @patch("subprocess.run")
    def test_visit_downloads_missing_video_and_metadata_once(self, run):
        self.video.unlink()
        self.write_json(".comments.json", [{"id": "saved", "text": "Already here"}])
        path = "/watch?v=" + self.id + "&t=42"
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"/static/download.js", response.data)
        self.assertIn(("/watch/download/" + self.id).encode(), response.data)
        run.assert_not_called()

        def fetch(command, *, cwd, **kwargs):
            options = self.download_options(command)
            self.assertFalse(options["skip_download"])
            self.assertTrue(options["writeinfojson"])
            self.assertTrue(options["writethumbnail"])
            self.assertFalse(options["writesubtitles"])
            stage = Path(cwd) / self.folder.name
            stage.mkdir()
            base = stage / self.base.name
            base.with_suffix(".webm").write_bytes(b"video")
            base.with_suffix(".info.json").write_text('{"title":"New video"}')
            base.with_suffix(".webp").write_bytes(b"image")
            base.with_suffix(".en.vtt").write_text("WEBVTT\n")
            self.assertEqual(self.client.get(self.path + ".webm").status_code, 404)
            self.assertEqual(self.download(self.id).status_code, 202)

        run.side_effect = fetch
        self.assertEqual(self.download(self.id).status_code, 204)
        self.assertEqual(self.download(self.id).status_code, 204)
        run.assert_called_once()
        self.assertNotIn(b"/static/download.js", self.client.get(path).data)
        data = self.page(path)
        self.assertEqual(data["video"]["title"], "New video")
        self.assertEqual(data["video"]["thumbnail"], self.path + ".webp")
        self.assertEqual(data["tracks"], [])
        self.assertEqual(data["comments"], [{"id": "saved", "text": "Already here"}])
        with self.client.get(data["sources"][0]["url"]) as media:
            self.assertEqual(media.data, b"video")

    @patch("subprocess.run")
    def test_download_only_missing_files(self, run):
        def fetch(command, *, cwd, **kwargs):
            options = self.download_options(command)
            stage = Path(cwd) / self.folder.name
            stage.mkdir()
            base = stage / self.base.name
            if options["skip_download"]:
                self.assertTrue(options["writeinfojson"])
                base.with_suffix(".info.json").write_text('{"title":"Updated"}')
            else:
                self.assertFalse(options["writeinfojson"])
                base.with_suffix(".mp4").write_bytes(b"mp4")

        run.side_effect = fetch
        self.base.with_suffix(".info.json").write_text('{"title":')
        self.assertIn(b"/static/download.js", self.client.get("/watch?v=" + self.id).data)
        self.assertEqual(self.download(self.id).status_code, 204)
        self.assertEqual(self.video.read_bytes(), b"0123456789")
        self.assertEqual(self.page()["video"]["title"], "Updated")
        self.video.unlink()
        self.assertEqual(self.download(self.id).status_code, 204)
        self.assertEqual(self.page()["video"]["title"], "Updated")
        self.assertEqual(self.page()["sources"][0]["url"], self.path + ".mp4")
        self.assertEqual(run.call_count, 2)

    @patch("subprocess.run")
    def test_failure_discards_unfinished_download_and_allows_retry(self, run):
        self.video.unlink()

        def fail(command, *, cwd, **kwargs):
            stage = Path(cwd) / self.folder.name
            stage.mkdir()
            (stage / self.video.name).write_bytes(b"partial")
            raise subprocess.CalledProcessError(1, ["private detail"])

        run.side_effect = fail
        response = self.download(self.id)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn(b"private detail", response.data)
        self.assertEqual(list(self.folder.iterdir()), [])
        run.side_effect = None
        self.assertEqual(self.download(self.id).status_code, 502)
        self.assertEqual(run.call_count, 2)

    @patch("subprocess.run")
    def test_download_rejects_invalid_requests(self, run):
        self.assertEqual(self.client.post("/watch/download/" + self.id).status_code, 403)
        self.assertEqual(self.download("not-an-id").status_code, 404)
        self.assertEqual(self.download("bad%20ID12345").status_code, 404)
        link = self.root / "yt00000000000"
        link.symlink_to(self.folder, target_is_directory=True)
        self.assertEqual(self.client.get("/watch?v=00000000000").status_code, 404)
        self.assertEqual(self.download("00000000000").status_code, 404)
        run.assert_not_called()

    def test_related_videos_open_in_mytube_without_becoming_downloads(self):
        with patch("backend.library.EXTRAS", self.root):
            extras = self.root / self.id
            extras.mkdir()
            (extras / "related.json").write_text('[{"id":"22222222222","title":"Next"}]')
            item = self.page()["related"][0]
            self.assertEqual(item["url"], "/watch?v=22222222222")
            self.assertFalse(item.get("local"))
            preview = self.page(item["url"])
            self.assertEqual(preview["video"]["title"], "Next")
            self.assertFalse(preview["has_info"])
            self.assertEqual(preview["sources"], [])


if __name__ == "__main__":
    unittest.main()

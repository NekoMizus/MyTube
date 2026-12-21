import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import create_app


class HomeTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.extras = self.root / "extras"
        extras = patch("src.library.EXTRAS", self.extras)
        extras.start()
        self.addCleanup(extras.stop)
        self.client = create_app({"TESTING": True, "VIDEOS": self.root}).test_client()

    def add_video(self, key, **info):
        folder = self.root / ("yt" + key)
        folder.mkdir()
        base = folder / folder.name
        base.with_suffix(".webm").write_bytes(b"local")
        if info:
            base.with_suffix(".info.json").write_text(json.dumps(info))
        return base

    def related(self, key, items):
        folder = self.extras / key
        folder.mkdir(parents=True)
        (folder / "related.json").write_text(json.dumps(items))

    def feed(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertNotIn("private", html)
        self.assertNotIn("<script>throw", html)
        self.assertNotIn("/static/download.js", html)
        start = '<script id="home-data" type="application/json">'
        return json.loads(html.split(start)[1].split("</script>")[0])["videos"]

    @patch("app.download")
    def test_empty_library_keeps_watch_form(self, download):
        self.assertEqual(self.feed(), [])
        html = self.client.get("/").data
        self.assertIn(b'action="/watch"', html)
        self.assertIn(b'name="v"', html)
        download.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_home_uses_public_summaries_and_cached_images(self):
        title = "</script><script>throw 1</script>"
        base = self.add_video("11111111111", title=title, channel="Demo", uploader_id="@demo",
                              categories=["Education"], duration=101, description="private",
                              formats=[{"url": "private"}])
        base.with_suffix(".webp").touch()
        base.with_suffix(".comments.json").write_text('[{"text":"private"}]')
        (base.parent / "channel.jpg").touch()
        (base.parent / "related-22222222222.jpg").touch()
        self.related("11111111111", [{"id": "22222222222", "channel": "Demo", "topic": "Film",
                                      "url": "private", "thumbnail": "private", "extra": "private"}])
        local, related = self.feed()
        self.assertEqual(local["title"], title)
        self.assertEqual(local["topic"], "Education")
        self.assertEqual(local["uploader_id"], "@demo")
        self.assertTrue(local["local"])
        self.assertEqual(local["thumbnail"], "/media/11111111111/yt11111111111.webp")
        self.assertEqual(local["avatar"], "/media/11111111111/channel.jpg")
        self.assertFalse(related["local"])
        self.assertEqual(related["topic"], "Film")
        self.assertEqual(related["thumbnail"], "/media/11111111111/related-22222222222.jpg")
        self.assertEqual(related["url"], "/watch?v=22222222222")

    def test_deduplicates_sources_and_prefers_downloads(self):
        self.add_video("11111111111")
        self.add_video("22222222222", title="Local")
        self.related("11111111111", [{"id": "22222222222", "title": "Duplicate"},
                                    {"id": "33333333333"}, {"id": "invalid"}, None])
        self.related("22222222222", [{"id": "33333333333"}, {"id": "44444444444"}])
        items = self.feed()
        self.assertEqual([v["id"] for v in items],
                         ["11111111111", "22222222222", "33333333333", "44444444444"])
        self.assertEqual(items[1]["title"], "Local")
        self.assertIn("/vi/33333333333/", items[2]["thumbnail"])

    def test_missing_metadata_and_unfinished_or_linked_files(self):
        base = self.add_video("11111111111")
        base.with_suffix(".info.json").write_text("{")
        base.with_suffix(".jpg").symlink_to(base.with_suffix(".webm"))
        base.with_suffix(".poster.webp").touch()
        (self.root / "yt22222222222").symlink_to(base.parent, target_is_directory=True)
        other = self.root / "yt33333333333"
        other.mkdir()
        (other / "yt33333333333.part.webm").touch()
        item, = self.feed()
        self.assertEqual(item["title"], "11111111111")
        self.assertEqual(item["channel"], "Local video")
        self.assertTrue(item["thumbnail"].endswith(".poster.webp"))

    @patch("app.download")
    def test_metadata_can_be_browsed_before_downloading(self, download):
        base = self.add_video("11111111111", title="Preview", channel="Example", upload_date="20240101")
        base.with_suffix(".webm").unlink()
        base.with_suffix(".jpg").touch()
        self.add_video("22222222222", title="Downloaded")
        self.related("22222222222", [{"id": "11111111111", "title": "Duplicate"}])
        local, preview = self.feed()
        self.assertEqual(local["title"], "Downloaded")
        self.assertFalse(preview["local"])
        self.assertEqual(preview["title"], "Preview")
        self.assertEqual(preview["timestamp"], 1704067200)
        self.assertTrue(preview["thumbnail"].endswith(".jpg"))
        self.assertIn(b"/watch/download/11111111111", self.client.get(preview["url"]).data)
        self.assertIn(b'<video id="video"', self.client.get("/watch").data)
        download.assert_not_called()

    def test_bad_fields_do_not_break_the_rest_of_the_feed(self):
        self.add_video("11111111111", title={"private": "text"}, channel=42, duration="private")
        self.related("11111111111", [{"id": "22222222222", "title": "Next", "topic": ["private"]}])
        first, second = self.feed()
        self.assertEqual(first["title"], "11111111111")
        self.assertEqual(first["channel"], "Local video")
        self.assertNotIn("duration", first)
        self.assertNotIn("topic", second)

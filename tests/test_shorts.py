import json
from unittest.mock import patch

from backend.accounts import database
from backend.catalog import is_short
from backend.channels import uploads
from backend.library import sync_library
from support import SignedInTest, post, signup


class ShortsTest(SignedInTest):
    def add_video(self, key, local=True, **fields):
        folder = self.root / ("yt" + key)
        folder.mkdir()
        base = folder / folder.name
        if local:
            base.with_suffix(".webm").write_bytes(b"local")
        base.with_suffix(".info.json").write_text(json.dumps({"title": key, **fields}))
        return base

    def feed(self, path="/shorts", client=None):
        response = (client or self.client).get(path)
        self.assertEqual(response.status_code, 200)
        tag = '<script id="home-data" type="application/json">'
        return json.loads(response.text.split(tag)[1].split("</script>")[0])

    def test_detection_and_channel_tabs(self):
        key = "11111111111"
        portrait = dict(width=360, height=640, duration=180)
        self.assertTrue(is_short(portrait, key))
        self.assertTrue(is_short(dict(portrait, width=640), key))
        self.assertFalse(is_short(dict(portrait, duration=181), key))
        self.assertFalse(is_short(dict(portrait, width=800), key))
        self.assertFalse(is_short(dict(portrait, is_short=False), key))
        self.assertFalse(is_short(dict(portrait, title="#shorts"), "nv:sm9"))
        self.assertFalse(is_short({"url": "https://other.example/shorts/" + key}, key))
        self.assertTrue(is_short({"original_url": "https://youtube.com/shorts/" + key}, key))
        entries = list(uploads({"entries": [
            {"url": "https://youtube.com/@creator/shorts", "entries": [{"id": key}]},
            {"url": "https://youtube.com/@creator/videos", "entries": [{"id": "22222222222"}]},
        ]}))
        self.assertTrue(entries[0]["is_short"])
        self.assertNotIn("is_short", entries[1])

    def test_related_shorts_shelf_keeps_only_public_card_fields(self):
        from backend.youtube import YoutubeDL, YoutubeTabIE, suggestions

        short = {
            "entityId": "shorts-11111111111",
            "onTap": {"innertubeCommand": {"reelWatchEndpoint": {"videoId": "11111111111"}}},
            "overlayMetadata": {"primaryText": {"content": "My Short"}},
        }
        shelf = {"reelShelfRenderer": {"items": [{"shortsLockupViewModel": short}]}}
        data = {"contents": {"twoColumnWatchNextResults": {
            "secondaryResults": {"secondaryResults": {"results": [shelf]}}
        }}}
        with YoutubeDL({"quiet": True}, auto_init=False) as ydl:
            item, = suggestions(data, YoutubeTabIE(ydl))
        self.assertEqual(item, {"id": "11111111111", "title": "My Short", "is_short": True})

    def test_feed_filters_library_and_backfills_older_downloads(self):
        self.add_video("11111111111", width=500, height=800, duration=90)
        self.add_video("22222222222", title="Another #Shorts")
        self.add_video("33333333333", duration=80, width=800, height=500)
        self.add_video("44444444444", is_short=True, local=False)
        keys = {"11111111111", "22222222222", "44444444444"}
        self.assertEqual({item["id"] for item in self.feed()["videos"]}, keys)
        with self.app.app_context():
            db = database()
            db.execute("UPDATE videos SET is_short = NULL, title = 'Updated title' WHERE id = '11111111111'")
            db.commit()
            sync_library(force=True)
        videos = {item["id"]: item for item in self.feed("/")["videos"]}
        self.assertEqual({key for key, item in videos.items() if item.get("is_short")}, keys)
        self.assertEqual(videos["11111111111"]["title"], "Updated title")

    @patch("backend.app.download")
    def test_links_and_get_do_not_download(self, download):
        path = "/shorts/11111111111"
        link = "https://m.youtube.com" + path + "?si=example"
        self.assertEqual(self.client.get("/", query_string={"q": link}).location, path)
        self.assertEqual(self.client.get("/watch", query_string={"v": link}).location, path)
        self.assertIn("No Shorts here yet", self.client.get("/shorts").text)
        page = self.feed(path)
        self.assertEqual(page["selected"], "11111111111")
        self.assertFalse(page["videos"][0]["local"])
        self.assertEqual(self.client.get("/shorts/nv:sm9").status_code, 404)
        self.assertEqual(self.client.get("/shorts/invalid").status_code, 404)
        self.assertEqual(self.web.test_client().get(path).status_code, 302)
        download.assert_not_called()

    def test_watch_download_and_comments_permissions(self):
        key = "11111111111"
        remote = "22222222222"
        self.add_video(key, is_short=True, comments=[{"id": "x", "text": "Test comment"}],
                       related=[{"id": remote, "title": "Other Short", "is_short": True}])
        self.assertEqual({row["id"] for row in self.feed()["videos"]}, {key, remote})
        url = "/watch?v=" + key + "&short=1"
        headers = {"Accept": "application/json"}
        result = self.client.get(url, headers=headers).json
        self.assertEqual(result["comments"][0]["text"], "Test comment")
        self.assertTrue(result["sources"])
        self.assertNotIn("related", result)
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        post(self.client, "/settings/categories/1", name="Viewers", watch="on")
        self.assertEqual([row["id"] for row in self.feed(client=member)["videos"]], [key])
        self.assertNotIn('id="open-comments"', member.get("/shorts").text)
        self.assertEqual(member.get(url, headers=headers).json["comments"], [])
        self.assertEqual(member.get("/shorts/" + remote).status_code, 403)
        post(self.client, "/settings/categories/1", name="Viewers")
        self.assertEqual(member.get("/shorts").status_code, 403)

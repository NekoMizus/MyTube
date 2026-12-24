from unittest.mock import patch

from backend.accounts import database
from support import SignedInTest, post, signup
from test_channels import CHANNEL, page_data


class SearchTest(SignedInTest):
    def member(self):
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        return member

    @patch("backend.search.youtube_search")
    @patch("backend.search.nico_search")
    def test_page_only_reads_matching_local_listings(self, nico, youtube):
        with self.app.app_context(), database() as db:
            db.executemany("""
                INSERT INTO videos (id, title, channel, uploader_id, topic, original, has_info)
                VALUES (?, ?, 'Café', '@artist', 'Music', ?, 1)
            """, [("11111111111", "100%_ Live", "local.webm"), ("22222222222", "Live", None),
                  ("33333333333", "Something else", "other.webm")])
        page = self.client.get("/?q=live+CAF%C3%89+music")
        self.assertEqual([v["id"] for v in page_data(page)["videos"]], ["11111111111", "22222222222"])
        self.assertNotIn("Something else", page.text)
        self.assertIn('data-layout="side-by-side"', page.text)
        self.assertIn('id="tab-youtube"', page.text)
        self.assertIn('id="tab-nico"', page.text)
        self.assertEqual(len(page_data(self.client.get("/?q=%25_+@artist"))["videos"]), 1)
        viewer = self.member()
        page = viewer.get("/?q=live")
        self.assertEqual([v["id"] for v in page_data(page)["videos"]], ["11111111111"])
        self.assertNotIn('id="tab-youtube"', page.text)
        self.assertNotIn('id="tab-nico"', page.text)
        self.assertNotIn('id="search-results"', self.client.get("/?q=++").text)
        nico.assert_not_called()
        youtube.assert_not_called()

    def test_local_paging(self):
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO videos (id, title, has_info) VALUES (?, 'Demo', 1)",
                           [(f"{i:011}",) for i in range(30)])
        first = page_data(self.client.get("/?q=demo"))
        self.assertTrue(first["more"])
        count = len(first["videos"])
        second = self.client.get(f"/search/local?q=demo&offset={count}").json
        self.assertFalse(second["more"])
        self.assertEqual([v["id"] for v in first["videos"] + second["videos"]], [f"{i:011}" for i in range(30)])
        self.assertEqual(self.client.get("/search/local?q=a&offset=-1").status_code, 400)

    def test_search_settings_are_per_user_and_independent_of_css(self):
        member = self.member()
        post(self.client, "/settings/categories/1", name="Members", watch="on", download="on")
        url = "/settings/search"
        self.assertIn(url, member.get("/settings").text)
        self.assertEqual(member.post(url, data={"layout": "tabbed"}).status_code, 403)
        self.assertEqual(post(member, url, layout="bad").status_code, 400)
        for layout in ("sequential", "tabbed", "side-by-side"):
            self.assertEqual(post(member, url, layout=layout, user_id=1).location, url)
            self.assertIn(f'value="{layout}" checked', member.get(url).text)
            page = member.get("/?q=music").text
            self.assertIn(f'data-layout="{layout}"', page)
            self.assertEqual('id="tab-local"' in page, layout == "tabbed")
            self.assertIn('data-layout="side-by-side"', self.client.get("/?q=music").text)

    @patch("backend.search.youtube_search")
    @patch("backend.search.nico_search")
    def test_source_validation_and_access(self, nico, youtube):
        member = self.member()
        url = "/search/youtube"
        self.assertEqual(post(member, url, q="cats").status_code, 403)
        self.assertEqual(self.client.post(url, data={"q": "cats"}).status_code, 403)
        self.assertEqual(post(self.client, "/search/other", q="cats").status_code, 404)
        for query in ("  ", "x" * 201, "a\0b"):
            self.assertEqual(post(self.client, url, q=query).status_code, 400)
        post(self.client, "/settings/categories/1", name="Members", download="on")
        self.assertEqual(post(member, url, q="cats").status_code, 403)
        self.assertEqual(member.get("/search/local?q=cats").status_code, 403)
        nico.assert_not_called()
        youtube.assert_not_called()

    @patch("backend.search.nico_search")
    @patch("backend.search.YoutubeDL")
    def test_youtube_uses_flat_results_and_local_watch_links(self, ydl, nico):
        extract = ydl.return_value.__enter__.return_value.extract_info
        item = {"id": "1" * 11, "title": "First", "channel": "Artist", "channel_id": CHANNEL,
                "url": "private", "formats": [{"url": "private"}], "duration": 45}
        extract.return_value = {"entries": [item, item, {"id": "bad"}, {"id": "nv:sm9"}]}
        response = post(self.client, "/search/youtube", q="  test & cats ")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(ydl.call_args.args[0]["extract_flat"])
        extract.assert_called_once_with("ytsearch20:test & cats", download=False, ie_key="YoutubeSearch")
        video, = response.json["videos"]
        self.assertEqual(video["url"], "/watch?v=" + item["id"])
        self.assertEqual(video["channel_id"], CHANNEL)
        self.assertEqual(video["duration"], 45)
        self.assertNotIn("private", response.text)
        self.assertNotIn("test & cats", self.client.get("/settings/logs").text)
        nico.assert_not_called()
        with self.app.app_context():
            self.assertEqual(database().execute("SELECT count(*) FROM videos").fetchone()[0], 0)

    @patch("backend.search.youtube_search")
    @patch("backend.nico_channels.api")
    def test_nico_listings_and_retryable_failure(self, api, youtube):
        item = {"id": "sm9", "title": "雪", "count": {"view": 18}, "owner": {"name": "雪だるま", "id": "42",
                "type": "user"}, "thumbnail": {"nHdUrl": "https://untrusted.example/secret"}}
        api.return_value = {"items": [item]}
        url = "/search/nico"
        response = post(self.client, url, q="雪")
        video, = response.json["videos"]
        self.assertEqual(api.call_args.kwargs["keyword"], "雪")
        self.assertEqual(video["id"], "nv:sm9")
        self.assertEqual(video["view_count"], 18)
        self.assertEqual(video["channel_id"], "nv:42")
        self.assertEqual(video["channel"], "雪だるま")
        self.assertNotIn("untrusted", response.text)
        api.side_effect = OSError("secret")
        response = post(self.client, url, q="雪")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret", response.text)
        api.side_effect = None
        api.return_value = {"items": []}
        self.assertEqual(post(self.client, url, q="雪").json["videos"], [])
        youtube.assert_not_called()

    @patch("backend.search.youtube_js")
    @patch("backend.search.YoutubeDL")
    def test_preferred_reader_falls_back_and_reuses_downloads(self, ydl, node):
        key = "1" * 11
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO videos (id, title, original) VALUES (?, 'Local copy', 'local.webm')", (key,))
        post(self.client, "/settings/sources", provider="youtube-js")
        node.side_effect = OSError("Unavailable")
        extract = ydl.return_value.__enter__.return_value.extract_info
        extract.return_value = {"entries": [{"id": key, "title": "Online copy"}]}
        response = post(self.client, "/search/youtube", q="copy")
        video, = response.json["videos"]
        node.assert_called_once_with("search", "copy", "videos")
        extract.assert_called_once()
        self.assertTrue(video["local"])
        self.assertEqual(video["title"], "Local copy")

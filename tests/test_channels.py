import json
from pathlib import Path
import sqlite3
from unittest.mock import call, patch

from yt_dlp.utils import DownloadError

from backend.app import create_api_app
from backend.channels import channel_url, fetch_image, image_url
from support import SignedInTest, post, signup, website_for

CHANNEL = "UC" + "a" * 22
PAGE = "/?channel=" + CHANNEL
UPDATE = "/channels/" + CHANNEL
AVATAR = "https://yt3.ggpht.com/avatar"
THUMB = "https://i.ytimg.com/vi/11111111111/thumb.jpg"


def playlist(*items, name="Example"):
    return {
        "channel_id": CHANNEL, "channel": name, "title": name + " - Videos",
        "uploader_id": "@example", "channel_follower_count": 1234,
        "channel_is_verified": True, "description": "About </script><script>throw 1</script>",
        "thumbnails": [{"id": "banner_uncropped", "url": AVATAR + "-banner", "preference": -5},
                       {"id": "avatar_uncropped", "url": AVATAR}],
        "entries": list(items),
    }


def entry(key="11111111111", title="Demo"):
    return {"id": key, "title": title, "duration": 47, "view_count": 1200,
            "timestamp": 1704000000, "thumbnails": [{"url": THUMB}],
            "url": "private", "formats": [{"url": "private"}], "comments": [{"text": "private"}]}


def page_data(response, name="home"):
    marker = f'<script id="{name}-data" type="application/json">'
    return json.loads(response.text.split(marker)[1].split("</script>")[0])


class ChannelTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)
        ydl = patch("backend.channels.YoutubeDL")
        self.ydl = ydl.start()
        self.addCleanup(ydl.stop)
        self.extract = self.ydl.return_value.__enter__.return_value.extract_info
        self.extract.return_value = playlist(entry())
        image = patch("backend.channels.fetch_image", return_value=("image/jpeg", b"thumbnail"))
        self.image = image.start()
        self.addCleanup(image.stop)

    def add(self):
        result = post(self.client, "/channels", channel="https://www.youtube.com/@example/videos?foo=test")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json, {"channel_id": CHANNEL, "missing": 0})

    @patch("subprocess.run")
    def test_flat_multitab_import_no_video_or_comments(self, run):
        self.extract.return_value = playlist(
            {"entries": [entry(), entry("invalid")]},
            {"entries": [entry(), entry("22222222222", "Short")]},
            {"entries": [entry("33333333333", "Live")]})
        self.add()
        self.extract.assert_called_once_with("https://www.youtube.com/@example", download=False, ie_key="YoutubeTab")
        options = self.ydl.call_args.args[0]
        self.assertTrue(options["skip_download"])
        self.assertTrue(options["extract_flat"])
        self.assertFalse(options["getcomments"])
        self.assertNotIn("playlist_items", options)
        self.assertEqual(self.image.call_args_list, [call(AVATAR), call(AVATAR + "-banner"), call(THUMB), call(THUMB), call(THUMB)])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM comments").fetchone()[0], 0)
        response = self.client.get(PAGE)
        self.assertNotIn(b"private", response.data)
        self.assertNotIn(b"<script>throw", response.data)
        data = page_data(response)
        self.assertEqual(data["channels"][0]["channel_follower_count"], 1234)
        self.assertEqual([v["title"] for v in data["videos"]], ["Demo", "Short", "Live"])
        for video in data["videos"]:
            self.assertFalse(video["local"])
            self.assertEqual(video["avatar"], "/thumbnails/" + CHANNEL)
            self.assertEqual(self.client.get(video["thumbnail"]).data, b"thumbnail")
        self.assertIn(b"No local videos", self.client.get("/watch").data)
        self.assertIn(b"/watch/download/11111111111", self.client.get("/watch?v=11111111111").data)
        run.assert_not_called()

    def test_updates_are_independent_and_retry_missing_images(self):
        self.add()
        self.image.reset_mock()
        self.image.return_value = ("image/png", b"new avatar")
        self.extract.return_value = playlist(name="Renamed")
        self.extract.return_value["channel_follower_count"] = None
        self.assertEqual(post(self.client, UPDATE + "/metadata").status_code, 200)
        self.assertEqual(self.ydl.call_args.args[0]["playlist_items"], "0")
        self.extract.assert_called_with("https://www.youtube.com/channel/" + CHANNEL,
                                        download=False, ie_key="YoutubeTab")
        self.assertEqual(self.image.call_args_list, [call(AVATAR), call(AVATAR + '-banner')])
        self.assertEqual(self.client.get("/thumbnails/" + CHANNEL).data, b"new avatar")
        video, = page_data(self.client.get(PAGE))["videos"]
        self.assertEqual(video["channel"], "Renamed")
        self.assertEqual(video["title"], "Demo")

        self.image.reset_mock()
        self.image.return_value = None
        self.extract.return_value = playlist(entry(title="New title"), entry("22222222222", "Added"))
        self.assertEqual(post(self.client, UPDATE + "/videos").json["missing"], 1)
        self.assertNotIn("playlist_items", self.ydl.call_args.args[0])
        self.image.assert_called_once_with(THUMB)
        data = page_data(self.client.get(PAGE))
        self.assertEqual(data["channels"][0]["channel"], "Renamed")
        self.assertEqual(data["channels"][0]["channel_follower_count"], 1234)
        self.assertEqual([v["title"] for v in data["videos"]], ["New title", "Added"])
        self.image.return_value = ("image/jpeg", b"retry")
        self.extract.return_value = playlist(entry("22222222222", "Added"))
        self.assertEqual(post(self.client, UPDATE + "/videos").json["missing"], 0)
        self.assertEqual(self.client.get("/thumbnails/22222222222").data, b"retry")
        self.assertEqual(self.client.get("/thumbnails/11111111111").status_code, 404)
        self.assertEqual(len(page_data(self.client.get(PAGE))["videos"]), 1)

    def test_shorts_job_imports_one_tab_and_preserves_full_channel(self):
        self.add()
        post(self.client, "/settings/downloader", config="shorts", socket_timeout="42")
        self.assertIn('id="get-shorts"', self.client.get("/shorts").text)
        self.assertIn('data-update="shorts"', self.client.get(PAGE).text)
        with self.db:
            self.db.execute("UPDATE channels SET videos_updated = '2020-01-01'")
        self.image.reset_mock()
        self.image.return_value = None
        self.extract.return_value = playlist(entry("22222222222", "Quick tour"), name="Tab title")
        result = post(self.client, UPDATE + "/shorts")
        self.assertEqual(result.json, {"channel_id": CHANNEL, "missing": 1, "shorts": 1})
        self.extract.assert_called_with("https://www.youtube.com/channel/" + CHANNEL + "/shorts",
                                        download=False, ie_key="YoutubeTab")
        self.assertEqual(self.ydl.call_args.args[0]["socket_timeout"], 42)
        self.assertIn("· Shorts</strong>", self.client.get("/settings/queue").text)
        self.assertEqual(self.db.execute("SELECT kind, state FROM jobs ORDER BY id DESC LIMIT 1").fetchone(),
                         ("shorts", "done"))
        self.image.assert_called_once_with(THUMB)
        self.image.return_value = ("image/jpeg", b"poster")
        self.assertEqual(post(self.client, UPDATE + "/shorts").json["missing"], 0)
        self.assertEqual(self.client.get("/thumbnails/22222222222").data, b"poster")
        self.assertEqual(self.client.get("/thumbnails/11111111111").data, b"thumbnail")
        self.assertEqual(self.db.execute("SELECT name, videos_updated FROM channels").fetchone(),
                         ("Example", "2020-01-01"))
        self.assertEqual(len(page_data(self.client.get(PAGE))["videos"]), 2)
        viewer = self.client.get("/shorts")
        self.assertIn('id="get-shorts"', viewer.text)
        short, = page_data(viewer)["videos"]
        self.assertEqual(short["title"], "Quick tour")
        self.assertFalse(short["local"])
        self.assertEqual(list(self.root.iterdir()), [])

    @patch("backend.channels.youtube_js")
    def test_shorts_from_handle_and_failed_refresh(self, node):
        self.extract.side_effect = DownloadError("private")
        node.return_value = playlist(entry())
        response = post(self.client, "/channels", mode="shorts", channel="https://youtube.com/@example/shorts")
        self.assertEqual(response.json, {"channel_id": CHANNEL, "missing": 0, "shorts": 1})
        node.assert_called_once_with("channel", "https://www.youtube.com/@example", "shorts")
        self.assertFalse(page_data(self.client.get(PAGE))["channels"][0]["listed"])
        node.return_value = dict(playlist(entry("22222222222")), channel_id="UC" + "b" * 22)
        self.assertEqual(post(self.client, UPDATE + "/shorts").status_code, 502)
        node.return_value = playlist()
        self.assertEqual(post(self.client, UPDATE + "/shorts").json["shorts"], 0)
        short, = page_data(self.client.get("/shorts"))["videos"]
        self.assertEqual(short["id"], "11111111111")

    def test_shorts_requires_youtube_channel_and_download_access(self):
        self.assertEqual(self.client.post("/channels", data={"channel": CHANNEL, "mode": "shorts"}).status_code, 403)
        for address in ("", "nv:42", "https://nicovideo.jp/user/42", "https://evil.test/@demo", "/shorts/11111111111"):
            self.assertEqual(post(self.client, "/channels", mode="shorts", channel=address).status_code, 400)
        self.assertEqual(post(self.client, UPDATE + "/shorts").status_code, 404)
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(post(member, "/channels", mode="shorts", channel=CHANNEL).status_code, 403)
        self.assertEqual(post(member, UPDATE + "/shorts").status_code, 403)
        self.assertNotIn("Get Shorts", member.get("/shorts").text)
        self.assertNotIn("Get Shorts", member.get(PAGE).text)
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)
        self.extract.assert_not_called()

    def test_incomplete_updates_leave_previous_data_intact_and_release_lock(self):
        self.add()
        self.extract.side_effect = [DownloadError("private"), playlist(None), playlist(entry("bad")),
                                    {**playlist(), "channel_id": "UC" + "z" * 22}, playlist()]
        for _ in range(4):
            response = post(self.client, UPDATE + "/videos")
            self.assertEqual(response.status_code, 502)
            self.assertNotIn(b"private", response.data)
            self.assertEqual(page_data(self.client.get(PAGE))["videos"][0]["title"], "Demo")
        self.assertEqual(post(self.client, UPDATE + "/videos").status_code, 200)
        data = page_data(self.client.get(PAGE))
        self.assertEqual(data["videos"], [])
        self.assertEqual(data["channels"][0]["channel"], "Example")

    def test_watch_sidebar_only_lists_accessible_channels(self):
        self.add()
        folder = self.root / "yt22222222222"
        folder.mkdir()
        (folder / (folder.name + ".mp4")).touch()
        watch = page_data(self.client.get("/watch"), "watch")
        self.assertEqual(watch["channels"], [{"channel_id": CHANNEL, "channel": "Example",
                                              "uploader_id": "@example", "avatar": "/thumbnails/" + CHANNEL}])
        self.assertEqual(watch["related"], [])
        post(self.client, "/settings/signups", signup="open", category=1)
        guest = self.web.test_client()
        signup(guest, "viewer", "open")
        self.assertEqual(page_data(guest.get("/watch"), "watch")["channels"], [])

    def test_watch_suggestions_reuse_channel_metadata_and_cached_thumbnails(self):
        self.add()
        folder = self.root / "yt22222222222"
        folder.mkdir()
        (folder / (folder.name + ".mp4")).touch()
        extras = self.root / "22222222222"
        extras.mkdir()
        (extras / "related.json").write_text('[{"id":"11111111111","title":"Old suggestion"}]')
        with patch("backend.library.EXTRAS", self.root):
            item, = page_data(self.client.get("/watch"), "watch")["related"]
        self.assertEqual(item["title"], "Demo")
        self.assertEqual(item["thumbnail"], "/thumbnails/11111111111")

    def test_rejects_unsafe_addresses_and_nonchannel_pages(self):
        for address in ("", "https://example.org/@demo", "https://youtube.com.evil/@demo",
                        "file:///tmp", "https://youtube.com/watch?v=11111111111", "channel/../bad",
                        "https://user@youtube.com/@demo", "@demo%2F..", "UC123"):
            self.assertEqual(post(self.client, "/channels", channel=address).status_code, 400)
        self.assertEqual(post(self.client, UPDATE + "/videos").status_code, 404)
        self.assertEqual(channel_url(CHANNEL), "https://www.youtube.com/channel/" + CHANNEL)
        self.assertEqual(channel_url("https://m.youtube.com/@カナ/shorts"), "https://www.youtube.com/@カナ")
        self.extract.assert_not_called()
        self.image.assert_not_called()

    def test_channel_access_requires_csrf_watch_and_download(self):
        self.assertEqual(self.client.post("/channels", data={"channel": "@test"}).status_code, 403)
        self.extract.assert_not_called()
        self.add()
        self.extract.reset_mock()
        guest = self.web.test_client()
        self.assertEqual(guest.get("/thumbnails/" + CHANNEL).status_code, 401)
        post(self.client, "/settings/signups", signup="open", category=1)
        signup(guest, "viewer", "open")
        self.assertEqual(post(guest, "/channels", channel="@test").status_code, 403)
        self.assertEqual(post(guest, UPDATE + "/metadata").status_code, 403)
        self.assertEqual(guest.get("/thumbnails/11111111111").status_code, 404)
        self.assertEqual(page_data(guest.get(PAGE)), {"channels": [], "videos": []})
        post(self.client, "/settings/users/2", category=1, watch="deny", download="allow", comments="deny")
        self.assertEqual(post(guest, UPDATE + "/videos").status_code, 403)
        self.assertEqual(guest.get("/thumbnails/" + CHANNEL).status_code, 403)
        self.extract.assert_not_called()

    @patch("subprocess.run")
    def test_opening_listing_gets_full_watch_metadata_and_survives_delisting(self, run):
        self.add()

        def download(command, *, cwd, **kwargs):
            self.assertTrue(any(s.endswith("watch.conf") for s in command))
            self.assertIn("--no-write-comments", command)
            folder = Path(cwd) / "yt11111111111"
            folder.mkdir()
            base = folder / folder.name
            base.with_suffix(".webm").write_bytes(b"movie")
            base.with_suffix(".info.json").write_text(json.dumps({
                "title": "Full title", "description": "Details", "channel_id": CHANNEL,
                "channel": "Old name", "chapters": [{"start_time": 0, "title": "Start"}]}))

        run.side_effect = download
        response = self.client.post("/watch/download/11111111111",
                                    headers={"X-MyTube": "watch", "X-CSRF-Token": self.token})
        self.assertEqual(response.status_code, 204)
        for result in (playlist(entry()), playlist()):
            self.extract.return_value = result
            self.assertEqual(post(self.client, UPDATE + "/videos").status_code, 200)
            video, = page_data(self.client.get(PAGE))["videos"]
            self.assertTrue(video["local"])
            self.assertEqual(video["title"], "Full title")
            data = page_data(self.client.get("/watch"), "watch")
            self.assertEqual(data["video"]["channel"], "Example")
            self.assertEqual(data["video"]["description"], "Details")
            self.assertEqual(data["video"]["chapters"][0]["title"], "Start")
        run.assert_called_once()


class ThumbnailTest(SignedInTest):
    @patch("backend.channels.requests.get")
    def test_only_bounded_cdn_images_are_saved(self, get):
        self.assertIsNone(image_url({"thumbnails": [{"url": "http://localhost/file"}]}, avatar=True))
        self.assertEqual(image_url({"id": "11111111111", "thumbnail": "https://evil.test/"}),
                         "https://i.ytimg.com/vi/11111111111/hqdefault.jpg")
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"Content-Type": "image/webp"}
        response.iter_content.return_value = [b"abc"]
        self.assertEqual(fetch_image(THUMB), ("image/webp", b"abc"))
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        with patch("backend.channels.MAX_IMAGE", 2):
            self.assertIsNone(fetch_image(THUMB))
        response.headers = {"Content-Type": "text/html"}
        self.assertIsNone(fetch_image(THUMB))


class CatalogTest(SignedInTest):
    def test_manual_import_picks_up_later_changes_and_clears_empty_arrays(self):
        folder = self.root / "yt11111111111"
        folder.mkdir()
        base = folder / folder.name
        base.with_suffix(".mp4").touch()
        base.with_suffix(".comments.json").write_text('[{"id":"1","text":"Hello"}]')
        self.assertIn(b"Hello", self.client.get("/watch").data)
        base.with_suffix(".comments.json").write_text("[]")
        base.with_suffix(".info.json").write_text('{"title":"Edited"}')
        base.with_suffix(".720p.webm").touch()
        result = self.app.test_cli_runner().invoke(args=["import-library"])
        self.assertEqual(result.exit_code, 0, result.output)
        data = page_data(self.client.get("/watch"), "watch")
        self.assertEqual(data["video"]["title"], "Edited")
        self.assertEqual(data["comments"], [])
        self.assertEqual(data["sources"][1]["height"], 720)

    def test_repeated_views_and_restart_use_sqlite_for_all_library_data(self):
        folder = self.root / "yt11111111111"
        folder.mkdir()
        base = folder / folder.name
        base.with_suffix(".mp4").touch()
        base.with_suffix(".en.vtt").touch()
        base.with_suffix(".info.json").write_text(json.dumps({
            "title": "Indexed", "channel_id": CHANNEL, "channel": "Demo", "formats": [{"url": "private-stream-url-do-not-import"}]}))
        base.with_suffix(".comments.json").write_text('[{"id":"x","text":"Saved comment"}]')
        extras = self.root / "extras"
        extra = extras / "11111111111"
        extra.mkdir(parents=True)
        (extra / "chapters.json").write_text('[{"start_time":0,"title":"Chapter"}]')
        (extra / "related.json").write_text('[{"id":"22222222222","title":"Suggested"}]')
        with patch("backend.library.EXTRAS", extras):
            self.client.get("/")
            with patch("backend.catalog.read_json", side_effect=AssertionError("Unexpected JSON read")):
                for _ in range(2):
                    self.assertEqual(len(page_data(self.client.get("/"))["videos"]), 2)
                    self.assertIn(b"Saved comment", self.client.get("/watch").data)
                app = create_api_app(self.app.config.copy())
            for path in (*extra.glob("*.json"), *folder.glob("*.json")):
                path.unlink()
            client = website_for(create_api_app(app.config.copy())).test_client()
            client.set_cookie("mytube", self.client.get_cookie("mytube").value)
            response = client.get("/watch")
            self.assertNotIn(b"/static/download.js", response.data)
            data = page_data(response, "watch")
            self.assertEqual(data["video"]["title"], "Indexed")
            self.assertEqual(data["video"]["chapters"][0]["title"], "Chapter")
            self.assertEqual(data["tracks"][0]["lang"], "en")
            self.assertEqual(data["related"][0]["title"], "Suggested")
            self.assertEqual(data["comments"][0]["text"], "Saved comment")
            self.assertFalse(b"private-stream-url-do-not-import" in self.db_path.read_bytes())


class CreatorTest(SignedInTest):
    @patch("backend.channels.fetch_image", return_value=("image/jpeg", b"avatar"))
    @patch("backend.channels.extract_channel")
    def test_discovery_only_fetches_once_and_includes_banner(self, extract, fetch):
        extract.return_value = playlist()
        for _ in range(2):
            response = post(self.client, "/channels", channel=CHANNEL, mode="discover")
            self.assertEqual(response.status_code, 200)
        extract.assert_called_once_with("https://www.youtube.com/channel/" + CHANNEL, videos=False)
        data = page_data(self.client.get(PAGE))
        self.assertTrue(data["channels"][0]["profile_loaded"])
        self.assertEqual(data["videos"], [])
        self.assertEqual(self.client.get(data["channels"][0]["banner"]).data, b"avatar")

    @patch("backend.channels.fetch_image", return_value=("image/jpeg", b"image"))
    @patch("backend.nico_channels.api")
    def test_nico_user_import(self, api, fetch):
        api.side_effect = [
            {"user": {"id": 42, "nickname": "Example", "followerCount": 10,
                      "icons": {"large": "https://img.nicoprofile.nimg.jp/avatars/42.jpg"}}},
            {"totalCount": 1, "items": [{"essential": {
                "id": "sm9", "title": "Demo", "count": {"view": 42}, "registeredAt": "2010-10-01T12:00:00+09:00",
                "thumbnail": {"largeUrl": "https://nicovideo.cdn.nimg.jp/42.jpg"}}}]},
        ]
        result = post(self.client, "/channels", channel="https://www.nicovideo.jp/user/42/video")
        self.assertEqual(result.json, {"channel_id": "nv:42", "missing": 0})
        data = page_data(self.client.get("/?channel=nv:42"))
        self.assertEqual(data["videos"][0]["id"], "nv:sm9")
        self.assertEqual(data["videos"][0]["view_count"], 42)
        self.assertEqual(data["channels"][0]["channel_follower_count"], 10)
        self.assertFalse(data["videos"][0]["local"])
        self.assertIsNone(channel_url("https://www.nicovideo.jp.example/user/42"))

    @patch("backend.channels.fetch_image", return_value=("image/jpeg", b"image"))
    @patch("backend.nico_channels.channel_page")
    def test_nico_official_channel_reuses_listing_metadata_and_images(self, page, fetch):
        address = "https://ch.nicovideo.jp/example/video"
        header = """
            <meta property="og:site_name" content="Example">
            <meta property="og:image" content="https://img.cdn.nimg.jp/icon.jpg">
            <meta property="og:description" content="A &amp; B">
            <script>content.channel_id = 'ch123';</script>
            <style>section.site_body {background-image:url(https://secure-dcdn.cdn.nimg.jp/banner.jpg);}</style>
        """
        card = """
            <a class="watchLink" href="https://www.nicovideo.jp/watch/so123">
                <img src="https://nicovideo.cdn.nimg.jp/123.jpg" alt="Episode 1">
                <strong data-style="videoLength">1:23</strong><p>Film</p>
                <dd>4,000</dd><dd>30</dd><p>2021/10/08(金) 19:00</p>
            </a>
        """
        page.side_effect = [(address, header), (address, header + card + '<a class="next" aria-disabled="false"></a>'),
                            (address, header + card.replace("123", "456"))]
        result = post(self.client, "/channels", channel=address, mode="discover")
        self.assertEqual(result.json, {"channel_id": "nv:ch123", "missing": 0})
        self.assertEqual(page.call_count, 1)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(post(self.client, "/channels/nv:ch123/videos").status_code, 200)
        self.assertEqual(page.call_count, 3)
        self.assertEqual(fetch.call_count, 4)
        data = page_data(self.client.get("/?channel=nv:ch123"))
        self.assertEqual(data["channels"][0]["description"], "A & B")
        self.assertTrue(data["channels"][0]["banner"])
        self.assertEqual([item["id"] for item in data["videos"]], ["nv:so123", "nv:so456"])
        first = data["videos"][0]
        self.assertEqual(first["duration"], 83)
        self.assertEqual(first["view_count"], 4000)
        self.assertEqual(first["timestamp"], 1633687200)
        self.assertEqual(first["title"], "Episode 1")
        self.assertFalse(first["local"])

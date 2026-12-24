import json
from unittest.mock import patch

from support import SignedInTest, post, signup
from test_channels import CHANNEL, entry, page_data


class PlaylistTest(SignedInTest):
    def setUp(self):
        super().setUp()
        ydl = patch("backend.playlists.YoutubeDL")
        self.ydl = ydl.start()
        self.addCleanup(ydl.stop)
        self.extract = self.ydl.return_value.__enter__.return_value.extract_info
        self.result = {"id": "PL123", "title": "Songs", "description": "Listen", "channel": "Me",
                       "entries": [entry(title="First"), entry("22222222222", "Second"), entry(title="First")]}
        self.extract.return_value = self.result
        images = patch("backend.channels.fetch_image", return_value=("image/jpeg", b"thumbnail"))
        self.image = images.start()
        self.addCleanup(images.stop)
        self.url = "/playlist/ytPL123/"
        self.page = "/playlist?p=ytPL123"

    def discover(self):
        result = post(self.client, self.url + "discover")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json, {"id": "ytPL123", "missing": 0})

    def items(self, client=None):
        return page_data((client or self.client).get(self.page), "playlist")["videos"]

    def test_all_aliases_flat_import_and_no_duplicate_requests(self):
        for path in ("/playlist?yt=PL123", "/playlist?p=PL123", self.page, "/playlist/youtube/PL123"):
            result = self.client.get(path)
            self.assertIn('data-id="ytPL123"', result.text)
            self.assertIn('data-update="discover"', result.text)
        self.extract.assert_not_called()
        self.discover()
        self.discover()
        self.extract.assert_called_once_with("https://www.youtube.com/playlist?list=PL123",
                                             download=False, ie_key="YoutubeTab")
        self.assertTrue(self.ydl.call_args.args[0]["extract_flat"])
        self.assertTrue(self.ydl.call_args.args[0]["skip_download"])
        self.assertEqual(self.image.call_count, 2)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual([v["title"] for v in self.items()], ["First", "Second", "First"])
        self.assertEqual(len({v["entry_id"] for v in self.items()}), 3)
        html = self.client.get("/playlist").text
        self.assertIn('src="/thumbnails/11111111111"', html)
        self.assertIn('Songs', html)
        self.assertNotIn("private", self.client.get(self.page).text)
        self.assertIn('Downloaded from YouTube', self.client.get("/playlist?yt=PL123").text)
        self.assertEqual(len(page_data(self.client.get("/"))["videos"]), 2)

    def test_nico_is_separate(self):
        for path in ("/playlist?nv=123", "/playlist?p=nv123", "/playlist/nico/123"):
            self.assertIn('data-id="nv123"', self.client.get(path).text)
        self.extract.return_value = {"id": "123", "title": "My list", "entries": [
            {"id": "sm9", "title": "Nico", "thumbnail": ["https://bad.example", "https://nicovideo.cdn.nimg.jp/42.jpg"]}]}
        result = post(self.client, "/playlist/nv123/discover")
        self.assertEqual(result.status_code, 200)
        self.extract.assert_called_once_with("https://www.nicovideo.jp/mylist/123", download=False,
                                             ie_key="NiconicoPlaylist")
        self.image.assert_called_once_with("https://nicovideo.cdn.nimg.jp/42.jpg")
        self.assertIn("nv:sm9", self.client.get("/playlist?nv=123").text)
        self.assertIn("Adding playlist", self.client.get("/playlist?yt=123").text)

    def test_metadata_and_listing_refresh_independently(self):
        self.discover()
        self.result.update(title="Changed", entries=[])
        self.assertEqual(post(self.client, self.url + "metadata").status_code, 200)
        self.assertEqual(self.ydl.call_args.args[0]["playlist_items"], "0")
        self.assertEqual(len(self.items()), 3)
        self.result.update(title="Ignored", entries=[entry("22222222222", "Only")])
        self.assertEqual(post(self.client, self.url + "videos").status_code, 200)
        self.assertIn("Changed", self.client.get(self.page).text)
        self.assertEqual([v["title"] for v in self.items()], ["Only"])
        self.result["entries"] = [None]
        self.assertEqual(post(self.client, self.url + "videos").status_code, 502)
        self.assertEqual([v["title"] for v in self.items()], ["Only"])

    def test_authorization_and_playlist_playback(self):
        self.discover()
        url = self.items()[2]["url"]
        preview = page_data(self.client.get(url), "watch")
        self.assertEqual(preview["playlist"]["index"], 2)
        self.assertEqual(preview["video"]["title"], "First")
        self.assertEqual(preview["video"]["poster"], "/thumbnails/11111111111")
        self.assertFalse(preview["has_info"])
        self.assertEqual(preview["sources"], [])
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(member.get(url).status_code, 403)
        self.assertEqual(member.get(url + "&player=1", headers={"Accept": "application/json"}).status_code, 403)
        self.assertEqual(member.get(self.page).status_code, 403)
        self.assertEqual(post(member, self.url + "videos").status_code, 403)
        self.assertEqual(self.client.post(self.url + "videos").status_code, 403)
        for path in ("/playlist?p=nvabc", "/playlist?yt=foo/bar", "/playlist?yt=", "/playlist?p=%2E%2E"):
            self.assertEqual(self.client.get(path).status_code, 404)
        folder = self.root / "yt11111111111"
        folder.mkdir()
        (folder / (folder.name + ".webm")).touch()
        items = self.items(member)
        self.assertEqual([v["title"] for v in items], ["First", "First"])
        self.assertNotIn("Second", member.get(self.page).text)
        current = page_data(member.get(items[1]["url"]), "watch")["playlist"]
        self.assertEqual(current["index"], 1)
        self.assertEqual(len(current["items"]), 2)

    def order(self, mode, scope="mine", items=None, client=None, revision=1):
        from support import csrf
        client = client or self.client
        return client.post("/playlists/ytPL123/order", headers={"X-CSRF-Token": csrf(client)},
                           json={"scope": scope, "revision": revision, "mode": mode, "entries": items})

    def test_shared_order_personal_order_revert_and_concurrent_updates(self):
        self.discover()
        post(self.client, "/settings/signups", signup="open", category=1)
        post(self.client, "/settings/categories/1", name="Members", watch="on", download="on")
        member = self.web.test_client()
        signup(member, "viewer", "open")
        original = [v["entry_id"] for v in self.items()]
        reorder = [original[1], original[2], original[0]]
        self.assertEqual(self.order("custom", "shared", reorder, member).status_code, 403)
        for invalid in ([], [original[1]] * 3, [5, 4, 7], [True, 2, 3]):
            self.assertEqual(self.order("custom", items=invalid).status_code, 400)
        self.assertEqual(self.order("custom", "shared", reorder).status_code, 204)
        self.assertEqual([v["entry_id"] for v in self.items(member)], reorder)
        self.assertEqual(self.order("source", client=member).status_code, 409)
        self.assertEqual(self.order("source", client=member, revision=2).status_code, 204)
        self.assertEqual([v["entry_id"] for v in self.items(member)], original)
        data = page_data(member.get(self.page), "playlist")
        self.assertEqual(data["source_order"], original)
        self.assertEqual(data["shared_order"], reorder)
        self.assertEqual([v["entry_id"] for v in self.items()], reorder)
        self.assertEqual(self.order("source", revision=2).status_code, 204)
        shared = self.client.get(self.page + "&order=shared")
        self.assertEqual([v["entry_id"] for v in page_data(shared, "playlist")["videos"]], reorder)
        self.assertIn(f"entry={original[0]}&amp;play=1", shared.text.split('id="play-all"')[1].split(">")[0])
        self.assertEqual(self.order("inherit", revision=2).status_code, 204)
        self.result["entries"].append(entry("33333333333", "New"))
        self.assertEqual(post(self.client, self.url + "videos").status_code, 200)
        self.assertEqual([v["entry_id"] for v in self.items()][:3], reorder)
        self.assertEqual(self.items()[-1]["title"], "New")
        self.assertEqual(self.order("inherit", client=member, revision=3).status_code, 204)
        self.assertEqual(self.items(member), self.items())
        self.assertEqual(self.order("source", "shared", revision=3).status_code, 204)
        self.assertEqual([v["entry_id"] for v in self.items()][:3], original)

    def test_sorting(self):
        self.result["entries"][1]["timestamp"] += 100
        self.result["entries"][1]["view_count"] += 500
        self.discover()
        for mode, first in (("latest", "Second"), ("oldest", "First"), ("popular", "Second"), ("source", "First")):
            self.assertEqual(self.order(mode).status_code, 204)
            self.assertEqual(self.items()[0]["title"], first)

    def test_optional_creator_link_and_views_match_imported_playlists(self):
        self.result.update(channel_id=CHANNEL, view_count=1234)
        self.discover()
        response = post(self.client, "/playlists/new", title="Songs", creator="Me", creator_id=CHANNEL,
                        view_count="1234")
        for page in (self.page, response.location):
            html = self.client.get(page).text
            self.assertIn(f'href="/?channel={CHANNEL}">Me</a>', html)
            self.assertIn("1,234 views", html)
        key = self.client.get("/playlists/mine").json["playlists"][0]["id"]
        edit = f"/playlists/{key}/edit"
        for invalid in ({"creator_id": "https://example.org"}, {"view_count": "-1"},
                        {"view_count": "1.5"}, {"view_count": str(2**63)}):
            post(self.client, edit, title="Invalid", action="metadata", **invalid)
            self.assertIn("1,234 views", self.client.get(response.location).text)
            self.assertNotIn("Invalid", self.client.get(response.location).text)
        post(self.client, edit, action="metadata", title="Edited", creator_id="nv:ch123", view_count="0")
        html = self.client.get(response.location).text
        self.assertIn('href="/?channel=nv:ch123">Me</a>', html)
        self.assertIn("0 views", html)
        post(self.client, edit, action="metadata", title="Edited", creator_id="", view_count="")
        self.assertNotIn('class="list-creator"', self.client.get(response.location).text)
        self.assertNotIn("0 views", self.client.get(response.location).text)
        description = "音楽" * 2500
        post(self.client, edit, action="metadata", title="Edited", description=description)
        self.assertIn(description, self.client.get(response.location).text)

    def test_saved_suggestion_keeps_creator_details_and_cover(self):
        folder = self.root / "yt11111111111"
        folder.mkdir()
        (folder / (folder.name + ".webm")).touch()
        (folder / "related-22222222222.jpg").write_bytes(b"cached")
        (folder / (folder.name + ".info.json")).write_text(json.dumps({
            "title": "Video", "related": [
                {"id": "22222222222", "title": "Song", "channel_id": CHANNEL, "channel": "Example",
                 "tags": ["music"], "like_count": 22, "channel_is_verified": True},
                {"id": "nv:sm9", "title": "Nico", "channel_id": "nv:321", "channel": "Creator"}]
        }))
        self.client.get("/")
        self.page = post(self.client, "/playlists/new", title="Music", video_id="22222222222").location
        item, = self.items()
        self.assertEqual(item["channel_id"], CHANNEL)
        self.assertTrue(item["channel_is_verified"])
        self.assertEqual(self.client.get(item["thumbnail"]).data, b"cached")
        self.assertIn(f'src="{item["thumbnail"]}"', self.client.get("/playlist").text)
        items = {item["id"]: item for item in page_data(self.client.get("/"))["videos"]}
        self.assertEqual(items["22222222222"]["tags"], ["music"])
        self.assertEqual(items["22222222222"]["like_count"], 22)
        self.page = post(self.client, "/playlists/new", title="Nico", video_id="nv:sm9").location
        self.assertEqual(self.items()[0]["channel_id"], "nv:321")
        self.assertEqual(self.items()[0]["thumbnail"], "")
        self.image.assert_not_called()

    def test_local_playlist_creation_editing_and_permissions(self):
        self.discover()
        post(self.client, "/settings/signups", signup="open", category=1)
        alice, bob = self.web.test_client(), self.web.test_client()
        signup(alice, "alice", "open")
        signup(bob, "bob", "open")
        post(alice, "/playlists/new", title="Can't add remote video", video_id="11111111111")
        self.assertEqual(alice.get("/playlists/mine").json["playlists"], [])
        folder = self.root / "yt11111111111"
        folder.mkdir()
        (folder / (folder.name + ".webm")).touch()
        self.client.get("/")
        response = post(alice, "/playlists/new", title="My songs", description="Local", video_id="11111111111")
        page = response.location
        self.assertIn("Locally created", alice.get(page).text)
        self.assertIn("First", alice.get(page).text)
        key = alice.get("/playlists/mine").json["playlists"][0]["id"]
        edit = f"/playlists/{key}/edit"
        self.assertEqual(post(bob, edit, action="delete").status_code, 403)
        self.assertEqual(post(alice, "/playlists/ytPL123/edit", action="metadata", title="Hack").status_code, 403)
        self.assertEqual(post(alice, edit, action="metadata", title="New title").status_code, 302)
        self.assertIn("New title", bob.get(page).text)
        items = page_data(alice.get(page), "playlist")["videos"]
        post(alice, edit, action="remove", entry_id=items[0]["entry_id"])
        self.assertEqual(page_data(alice.get(page), "playlist")["videos"], [])
        post(alice, edit, action="add", video_id="11111111111")
        self.assertEqual(len(page_data(alice.get(page), "playlist")["videos"]), 1)
        post(alice, edit, action="delete")
        self.assertEqual(alice.get(page).status_code, 404)
        self.assertTrue((folder / (folder.name + ".webm")).exists())

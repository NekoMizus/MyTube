import json
from unittest.mock import patch

from backend.accounts import database
from backend.library import sync_library
from support import AppTest, credentials, csrf, login
from test_api_sessions import ROOT, SessionTest
from test_channels import page_data

VIDEO = "11111111111"
WATCH = "/watch/" + VIDEO
CHANNEL = "UC" + "b" * 22


class HeadlessTest(AppTest):
    def test_first_run_from_setup_to_playback_without_a_website(self):
        self.assertEqual(set(self.app.blueprints), {"api"})
        self.assertIsNone(self.app.static_folder)
        self.assertIsNone(self.app.template_folder)
        device = self.app.test_client(use_cookies=False)
        self.assertEqual(device.get(ROOT + "/info").json["signup"], "setup")
        setup = dict(credentials("admin"), mode="setup", device="Test tablet")
        session = device.post(ROOT + "/auth/signup", json=setup)
        self.assertEqual(session.status_code, 201)
        self.assertNotIn("Set-Cookie", session.headers)
        headers = {"Authorization": "Bearer " + session.json["token"]}
        self.assertTrue(device.get(ROOT + "/me", headers=headers).json["admin"])
        self.assertEqual(device.get(ROOT + "/admin/signups", headers=headers).json["signup"], "closed")
        self.assertEqual(device.post(ROOT + "/auth/signup", json=setup).status_code, 403)
        self.assertEqual(device.get(ROOT + "/home", headers=headers).json["videos"], [])

        def download(folder):
            folder.mkdir()
            (folder / (folder.name + ".webm")).write_bytes(b"media")
            (folder / (folder.name + ".info.json")).write_text('{"title":"From API"}')

        worker = self.app.extensions["downloads"]
        with patch("backend.app.download", download), patch.object(worker, "start", side_effect=worker.drain):
            queued = device.post(ROOT + "/downloads", headers=headers, json={"kind": "video", "video_id": VIDEO})
        self.assertEqual(queued.status_code, 202)
        self.assertEqual(device.get(queued.location, headers=headers).json["state"], "done")
        detail = device.get(ROOT + WATCH, headers=headers).json
        self.assertEqual(detail["video"]["title"], "From API")
        link = detail["sources"][0]["url"]
        self.assertTrue(link.startswith(ROOT + "/media/"))
        with device.get(link, headers={"Range": "bytes=0-1"}) as media:
            self.assertEqual(media.data, b"me")
        self.assertEqual(device.get(ROOT + "/me/export", headers=headers).json["account"]["username"], "admin")
        self.assertEqual(device.post(ROOT + "/auth/logout", headers=headers).status_code, 204)
        self.assertEqual(device.get(link).status_code, 401)


class ViewsTest(SessionTest):
    def setUp(self):
        super().setUp()
        folder = self.root / ("yt" + VIDEO)
        folder.mkdir()
        base = folder / folder.name
        base.with_suffix(".webm").write_bytes(b"video")
        base.with_suffix(".jpg").write_bytes(b"image")
        base.with_suffix(".info.json").write_text(json.dumps({
            "title": "Local", "description": "Demo", "channel": "Example", "channel_id": CHANNEL,
            "is_short": True, "duration": 30, "formats": [{"url": "private"}],
        }))
        base.with_suffix(".comments.json").write_text('[{"id":"1","text":"hello"}]')
        with self.app.app_context():
            sync_library()

    def test_backend_has_no_website_or_cookie_access(self):
        for rule in self.app.url_map.iter_rules():
            self.assertTrue(rule.rule.startswith(ROOT + "/"), rule)
        for path in ("/", "/login", "/watch", "/settings", "/api/docs", "/static/ui.js", "/playlist"):
            result = self.remote.get(path)
            self.assertEqual(result.status_code, 404)
            self.assertTrue(result.is_json)
        api_spec = self.get("/openapi.json", {})
        self.assertEqual(api_spec.status_code, 200)
        self.assertEqual(api_spec.json, self.browser.get(ROOT + "/openapi.json").json)
        login(self.browser, "owner")
        same = self.app.test_client()
        token = csrf(self.browser)
        same.set_cookie("mytube", self.browser.get_cookie("mytube").value)
        self.assertEqual(same.get(ROOT + "/me", headers={"X-CSRF-Token": token}).status_code, 401)
        browser_login = same.post(ROOT + "/auth/login", headers={"X-CSRF-Token": token},
                                  json={"username": "owner", "password": "test password 123"})
        self.assertEqual(browser_login.status_code, 403)
        self.assertNotIn("Set-Cookie", browser_login.headers)
        self.assertEqual(self.browser.get("/").status_code, 200)
        self.assertEqual(self.browser.get("/api/docs").status_code, 200)
        self.assertEqual(self.login("owner").status_code, 200)

    def test_share_links_and_api_assets_respect_the_mount_point(self):
        playlist = self.send("/playlists", {"title": "Mine", "video_id": VIDEO}).json["id"]
        data = self.remote.get(ROOT + WATCH + "?list=" + playlist, headers=self.headers,
                               environ_overrides={"SCRIPT_NAME": "/mytube"}).json
        self.assertEqual(data["video"]["url"], "/mytube/watch?v=" + VIDEO)
        self.assertEqual(data["playlist"]["url"], "/mytube/playlist?p=" + playlist)
        self.assertTrue(data["playlist"]["items"][0]["url"].startswith(
            "/mytube/watch?v=" + VIDEO + "&list=" + playlist + "&entry="))
        self.assertTrue(data["sources"][0]["url"].startswith("/mytube" + ROOT + "/media/"))

    def test_website_and_standalone_clients_get_the_same_views(self):
        def normalize(value):
            # Browser markup uses cookies. A standalone client gets a signed URL for the same file.
            if isinstance(value, str) and value.startswith(ROOT + "/media/"):
                return value.removeprefix(ROOT).partition("?")[0]
            if isinstance(value, dict):
                return {key: normalize(item) for key, item in value.items()}
            if isinstance(value, list):
                return [normalize(item) for item in value]
            return value

        login(self.browser, "owner")
        for path, endpoint, name in (("/", "/home", "home"), ("/watch?v=" + VIDEO, WATCH, "watch"),
                                     ("/shorts/" + VIDEO, "/shorts?v=" + VIDEO, "home")):
            with self.subTest(path=path):
                html = self.browser.get(path)
                snapshot = self.get(endpoint).json
                self.assertEqual(snapshot["settings"], page_data(html, "recommendation"))
                for key, value in page_data(html, name).items():
                    self.assertEqual(normalize(snapshot[key]), value, key)

    def test_website_can_keep_seeking_after_external_media_tickets_expire(self):
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO chat_replay VALUES (?,5,0,'hello')", (VIDEO,))
        login(self.browser, "owner")
        headers = {"X-CSRF-Token": csrf(self.browser)}
        chat = self.browser.get(ROOT + WATCH, headers=headers).json["chat_url"]
        self.assertEqual(chat, ROOT + "/videos/" + VIDEO + "/chat")
        self.assertEqual(self.browser.get(chat, headers=headers).json["items"][0]["text"], "hello")
        player = self.browser.get(ROOT + WATCH + "?mode=player", headers=headers).json
        link = player["sources"][0]["url"]
        self.assertEqual(link, page_data(self.browser.get("/watch?v=" + VIDEO), "watch")["sources"][0]["url"])
        preview = self.browser.get(ROOT + "/videos", headers=headers).json["items"][0]["preview_url"]
        self.assertEqual(preview, "/media/" + VIDEO + "/preview")
        signed = self.browser.get(ROOT + WATCH, headers={**headers, **self.owner}).json["sources"][0]["url"]
        guest = self.browser.application.test_client(use_cookies=False)
        with patch("backend.api.common.MEDIA_LIFETIME", -1):
            self.assertEqual(self.browser.get(signed).status_code, 401)
            for url in (link, preview):
                self.assertEqual(guest.get(url).status_code, 401)
                with self.browser.get(url, headers={"Range": "bytes=1-3"}) as media:
                    self.assertEqual(media.status_code, 206)
                    self.assertEqual(media.data, b"ide")
        self.assertEqual(self.browser.post(ROOT + "/auth/logout", headers=headers).status_code, 204)
        self.assertEqual(self.browser.get(link).status_code, 401)

    def test_complete_snapshots_and_signed_assets(self):
        self.assertEqual(self.get("/navigation").json["first"], VIDEO)
        with patch("backend.api.views.sync_library") as scan:
            sidebar = self.get("/navigation?refresh=false").json
            scan.assert_not_called()
        self.assertEqual(sidebar["notifications"], self.get("/notifications").json)
        self.assertEqual(sidebar["first"], VIDEO)
        self.assertEqual(self.get("/navigation?refresh=later").status_code, 400)
        for path in ("/home", "/home?channel=" + CHANNEL, "/home?feed=saved", "/shorts?v=" + VIDEO,
                     "/library/choices", "/library/recommendations"):
            response = self.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertEqual(response.json["videos"][0]["id"], VIDEO)
            self.assertNotIn("private", response.text)
        self.assertIn("weights", self.get("/home").json["settings"])
        playlist = self.send("/playlists", {"title": "List", "video_id": VIDEO}).json["id"]
        data = self.get(WATCH + "?list=" + playlist).json
        self.assertEqual(data["playlist"]["items"][0]["id"], VIDEO)
        self.assertEqual(data["video"]["description"], "Demo")
        self.assertFalse(data["needs_download"])
        self.assertFalse(data["needs_thumbnail"])
        self.assertEqual(data["comments"][0]["text"], "hello")
        for url, expected in ((data["video"]["thumbnail"], b"image"), (data["sources"][0]["url"], b"video")):
            with self.remote.get(url) as response:
                self.assertEqual(response.data, expected)
        self.assertNotIn("comments", self.get(WATCH + "?mode=player").json)
        short = self.get(WATCH + "?mode=short").json
        self.assertEqual(short["comments"], data["comments"])
        self.assertNotIn("related", short)
        with patch("backend.playback.probe", return_value={"video": "vp9"}):
            self.assertEqual(self.get("/videos/" + VIDEO + "/stats").json, {"size": 5, "video": "vp9"})
        self.assertEqual(self.get("/videos/" + VIDEO + "/stats?file=../test").status_code, 404)
        with patch("backend.api.catalog.sponsor_segments", return_value=[]):
            self.assertEqual(self.get("/videos/" + VIDEO + "/sponsors").json["segments"], [])
        with patch("backend.api.catalog.sponsor_segments", return_value=None):
            self.assertEqual(self.get("/videos/" + VIDEO + "/sponsors").status_code, 502)

    def test_visibility_aliases_and_unknown_download_preview(self):
        self.assertEqual(self.get("/home?feed=bad").status_code, 400)
        self.assertEqual(self.get(WATCH + "?mode=bad").status_code, 400)
        self.assertEqual(self.get("/shorts?v=bad").status_code, 400)
        missing = "/watch/33333333333"
        self.assertTrue(self.get(missing).json["needs_download"])
        self.assertEqual(self.get("/jobs").json["items"], [])
        (self.root / "yt22222222222").symlink_to(self.root / ("yt" + VIDEO), target_is_directory=True)
        self.assertEqual(self.get("/watch/22222222222").status_code, 404)
        app = self.token()
        for path in ("/home", WATCH, "/shorts", "/library/recommendations", "/navigation"):
            self.assertEqual(self.get(path, app).status_code, 403)
        self.headers = self.member()
        with self.app.app_context(), database() as db:
            db.execute("UPDATE categories SET comments=0")
            db.execute("INSERT INTO videos (id,title) VALUES ('nv:sm9','Alias')")
            db.execute("INSERT INTO video_merges VALUES ('nv:sm9',?)", (VIDEO,))
        self.assertEqual(self.get("/navigation").json["redirects"], {"nv:sm9": VIDEO})
        self.assertEqual(self.get("/watch/nv:sm9").json["video"]["id"], VIDEO)
        self.assertEqual(self.get(WATCH).json["comments"], [])
        self.assertEqual(self.get(missing).status_code, 404)

    def test_website_presentation_data_and_stable_links(self):
        result = self.remote.get(ROOT + WATCH, headers={**self.owner, "Prefer": "media=website"})
        link = result.json["sources"][0]["url"]
        self.assertTrue(link.startswith("/media/"))
        self.assertNotIn("ticket", result.text)
        self.assertEqual(self.remote.get(link).status_code, 404)
        account = self.get("/me").json
        self.assertTrue(account["css_enabled"])
        self.assertFalse(account["has_css"])
        self.assertEqual(account["permission_info"]["watch"]["label"], "Watch videos")
        settings = self.get("/me/recommendations").json
        self.assertIn("block_shorts", settings["groups"]["blocks"])
        self.assertEqual(settings["rules"]["block_shorts"]["icon"], "shorts")
        blocks = self.get("/home").json["settings"]["block_options"]
        self.assertEqual([block["id"] for block in blocks], settings["groups"]["blocks"])
        for block in blocks:
            rule = settings["rules"][block["id"]]
            for key in ("enabled", "mode", "modes", "value"):
                self.assertEqual(block[key], rule[key])
        self.assertIn("side-by-side", self.get("/me/search").json["layouts"])
        self.assertNotIn("has_css", self.get("/me", self.token()).json)

    def test_editor_snapshot_uses_entry_ids_and_visible_order(self):
        result = self.send("/playlists", {"title": "Mine", "video_id": VIDEO}).json
        path = "/playlists/" + result["id"]
        self.send(path + "/items", {"video_id": VIDEO})
        view = self.get(path + "/snapshot").json
        entries = [item["entry_id"] for item in view["items"]]
        self.assertEqual(len(set(entries)), 2)
        self.assertEqual(view["shared_order"], entries)
        self.assertEqual(view["playback_order"], entries)
        self.send(path + "/order", {"scope": "mine", "mode": "custom", "revision": view["revision"],
                                    "entries": entries[::-1]}, "PUT")
        updated = self.get(path + "/snapshot").json
        self.assertEqual(updated["playback_order"], entries[::-1])
        self.assertEqual(updated["shared_order"], entries)
        self.assertEqual(self.get(path + "/snapshot", self.token()).status_code, 403)
        self.assertFalse(self.get(path + "/snapshot", self.member()).json["editable"])

    def test_website_keeps_large_directories_and_repeated_playlist_entries(self):
        # The JSON collection pages stop at 100. The editor needs every entry.
        keys = [f"local-{index:032x}" for index in range(101)]
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO playlists (id, source, owner_id, title) VALUES (?, 'local', 1, ?)",
                           [(key, f"List {index}") for index, key in enumerate(keys)])
            db.executemany("INSERT INTO playlist_items (playlist_id, video_id, position) VALUES (?, ?, ?)",
                           [(keys[0], VIDEO, index) for index in range(105)])
        login(self.browser, "owner")
        directory = self.browser.get("/playlist")
        self.assertEqual(directory.text.count('class="list-card"'), len(keys))
        data = page_data(self.browser.get("/playlist?p=" + keys[0]), "playlist")
        self.assertEqual(len(data["videos"]), 105)
        self.assertEqual(len(set(data["source_order"])), 105)
        self.assertEqual(data["source_order"], [item["entry_id"] for item in data["videos"]])

    def test_personal_lists_queue_and_availability(self):
        self.send("/playlists", {"title": "Mine", "video_id": VIDEO})
        self.assertEqual(self.get("/me/playlists").json["playlists"][0]["title"], "Mine")
        with patch.object(self.app.extensions["downloads"], "start"):
            queued = self.send("/downloads", {"kind": "video", "video_id": "33333333333"})
            self.assertEqual(queued.status_code, 202)
            self.assertEqual(self.get("/jobs/availability").json["videos"], {"33333333333": "queued"})
            job = self.get("/queue").json["items"][0]
            self.assertNotIn("payload", job)
            self.assertEqual(job["target"], "33333333333")
            app = self.token()
            for path in ("/queue", "/jobs/availability", "/me/playlists"):
                self.assertEqual(self.get(path, app).status_code, 403)
            self.headers = self.member()
            self.assertEqual(self.get("/me/playlists").json["playlists"], [])
            self.assertEqual(self.get("/queue").json["items"], [])
            self.assertEqual(self.get("/jobs/availability").status_code, 403)

    def test_export_contains_my_ordered_list_and_requests_without_playback_credentials(self):
        playlist = self.send("/playlists", {"title": "Saved", "video_id": VIDEO}).json
        order = {"scope": "mine", "mode": "latest", "revision": playlist["revision"]}
        path = f"/playlists/{playlist['id']}/order"
        self.assertEqual(self.send(path, order, "PUT").status_code, 204)
        with patch.object(self.app.extensions["downloads"], "start"):
            task = {"kind": "subtitles", "video_id": VIDEO, "language": "en"}
            self.assertEqual(self.send("/downloads", task).status_code, 202)
        response = self.get("/me/export")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertNotIn("ticket=", response.text)
        data = response.json
        self.assertEqual(data["playlists"][0]["items"][0]["video_id"], VIDEO)
        self.assertEqual(data["playlist_orders"][0]["mode"], "latest")
        self.assertEqual(data["downloads"][0]["request"]["language"], "en")
        other = self.get("/me/export", self.member()).json
        for key in ("downloads", "playlists", "playlist_orders"):
            self.assertEqual(other[key], [])

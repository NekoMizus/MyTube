import json
from unittest.mock import patch

from app import create_api_app
from src.accounts import database
from support import AppTest, credentials, csrf, login
from test_api_sessions import ROOT, SessionTest
from test_channels import page_data

VIDEO = "11111111111"
WATCH = "/watch/" + VIDEO
CHANNEL = "UC" + "b" * 22


class HeadlessTest(AppTest):
    factory = staticmethod(create_api_app)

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
        with patch("app.download", download), patch.object(worker, "start", side_effect=worker.drain):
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
        self.backend = create_api_app(self.app.config.copy())
        self.remote = self.backend.test_client(use_cookies=False)

    def test_backend_has_no_website_or_cookie_access(self):
        for rule in self.backend.url_map.iter_rules():
            self.assertTrue(rule.rule.startswith(ROOT + "/"), rule)
        for path in ("/", "/login", "/watch", "/settings", "/api/docs", "/static/ui.js", "/playlist"):
            result = self.remote.get(path)
            self.assertEqual(result.status_code, 404)
            self.assertTrue(result.is_json)
        api_spec = self.get("/openapi.json", {})
        self.assertEqual(api_spec.status_code, 200)
        self.assertEqual(api_spec.json, self.client.get(ROOT + "/openapi.json").json)
        login(self.client, "owner")
        same = self.backend.test_client()
        token = csrf(self.client)
        same.set_cookie("mytube", self.client.get_cookie("mytube").value)
        self.assertEqual(same.get(ROOT + "/me", headers={"X-CSRF-Token": token}).status_code, 401)
        browser_login = same.post(ROOT + "/auth/login", headers={"X-CSRF-Token": token},
                                  json={"username": "owner", "password": "test password 123"})
        self.assertEqual(browser_login.status_code, 403)
        self.assertNotIn("Set-Cookie", browser_login.headers)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/api/docs").status_code, 200)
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

        login(self.client, "owner")
        for path, endpoint, name in (("/", "/home", "home"), ("/watch?v=" + VIDEO, WATCH, "watch"),
                                     ("/shorts/" + VIDEO, "/shorts?v=" + VIDEO, "home")):
            with self.subTest(path=path):
                html = self.client.get(path)
                snapshot = self.get(endpoint).json
                self.assertEqual(snapshot["settings"], page_data(html, "recommendation"))
                for key, value in page_data(html, name).items():
                    self.assertEqual(normalize(snapshot[key]), value, key)

    def test_website_can_keep_seeking_after_external_media_tickets_expire(self):
        login(self.client, "owner")
        headers = {"X-CSRF-Token": csrf(self.client)}
        player = self.client.get(ROOT + WATCH + "?mode=player", headers=headers).json
        link = player["sources"][0]["url"]
        self.assertEqual(link, page_data(self.client.get("/watch?v=" + VIDEO), "watch")["sources"][0]["url"])
        preview = self.client.get(ROOT + "/videos", headers=headers).json["items"][0]["preview_url"]
        self.assertEqual(preview, "/media/" + VIDEO + "/preview")
        signed = self.client.get(ROOT + WATCH, headers={**headers, **self.owner}).json["sources"][0]["url"]
        guest = self.app.test_client(use_cookies=False)
        with patch("src.api.common.MEDIA_LIFETIME", -1):
            self.assertEqual(self.client.get(signed).status_code, 401)
            for url in (link, preview):
                self.assertEqual(guest.get(url).status_code, 401)
                with self.client.get(url, headers={"Range": "bytes=1-3"}) as media:
                    self.assertEqual(media.status_code, 206)
                    self.assertEqual(media.data, b"ide")
        self.assertEqual(self.client.post(ROOT + "/auth/logout", headers=headers).status_code, 204)
        self.assertEqual(self.client.get(link).status_code, 401)

    def test_complete_snapshots_and_signed_assets(self):
        self.assertEqual(self.get("/navigation").json["first"], VIDEO)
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
        with patch("src.playback.probe", return_value={"video": "vp9"}):
            self.assertEqual(self.get("/videos/" + VIDEO + "/stats").json, {"size": 5, "video": "vp9"})
        self.assertEqual(self.get("/videos/" + VIDEO + "/stats?file=../test").status_code, 404)
        with patch("src.api.catalog.sponsor_segments", return_value=[]):
            self.assertEqual(self.get("/videos/" + VIDEO + "/sponsors").json["segments"], [])
        with patch("src.api.catalog.sponsor_segments", return_value=None):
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

    def test_personal_lists_queue_and_availability(self):
        self.send("/playlists", {"title": "Mine", "video_id": VIDEO})
        self.assertEqual(self.get("/me/playlists").json["playlists"][0]["title"], "Mine")
        with patch.object(self.backend.extensions["downloads"], "start"):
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

import json
from unittest.mock import patch

from app import create_api_app
from src.accounts import database
from support import csrf, login
from test_api_sessions import ROOT, SessionTest

VIDEO = "11111111111"
WATCH = "/watch/" + VIDEO
CHANNEL = "UC" + "b" * 22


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
            self.assertTrue(rule.build_only or rule.rule.startswith(ROOT + "/"), rule)
        for path in ("/", "/login", "/watch", "/settings", "/api/docs", "/static/ui.js", "/playlist"):
            result = self.remote.get(path)
            self.assertEqual(result.status_code, 404)
            self.assertTrue(result.is_json)
        self.assertEqual(self.get("/openapi.json", {}).status_code, 200)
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

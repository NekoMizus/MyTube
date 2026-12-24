from unittest.mock import patch

from backend.app import create_api_app
from backend.accounts import database, digest
from backend.api.common import media_signer
from api_support import PASSWORD, ROOT, SessionTest, credentials


class IdentityTest(SessionTest):
    def test_search_layout_is_private_to_the_account(self):
        path = "/me/search"
        member = self.member()
        self.assertEqual(self.send(path, {"layout": "tabbed"}, "PUT").status_code, 204)
        self.assertEqual(self.send(path, {"layout": "unknown"}, "PUT").status_code, 400)
        self.assertEqual(self.get(path).json["layout"], "tabbed")
        self.assertEqual(self.get(path, member).json["layout"], "side-by-side")
        self.assertEqual(self.send(path, {"layout": "sequential"}, "PUT", self.token()).status_code, 403)

    def test_manage_other_devices_and_revoke_only_their_media_access(self):
        other_account = self.member()
        app = self.token()
        name = "Living room TV"
        signed_in = self.send("/auth/login", {"username": "owner", "password": PASSWORD, "device": name}, headers={})
        phone = {"Authorization": "Bearer " + signed_in.json["token"]}
        other = self.send("/auth/login", {"username": "owner", "password": PASSWORD, "device": "Desktop"}, headers={})
        desktop = {"Authorization": "Bearer " + other.json["token"]}
        devices = self.get("/me/sessions").json["items"]
        self.assertEqual(len(devices), 3)
        self.assertTrue(devices[0]["current"])
        self.assertEqual(devices[1]["kind"], "app")
        self.assertEqual(devices[1]["name"], "Desktop")
        self.assertEqual(devices[2]["kind"], "app")
        self.assertEqual(devices[2]["name"], name)
        self.assertEqual(set(devices[2]), {"id", "name", "kind", "created", "expires", "current"})
        self.assertEqual(self.get("/me/sessions?limit=1", phone).json["items"][0]["name"], name)
        self.assertEqual(len(self.get("/me/sessions", other_account).json["items"]), 1)
        self.assertEqual(self.get("/me/sessions", app).status_code, 403)
        self.assertNotIn(name, self.get("/me/export").text)
        self.assertNotIn(name, self.get("/admin/logs").text)
        folder = self.root / "yt11111111111"
        folder.mkdir()
        (folder / "yt11111111111.webm").write_bytes(b"video")
        url = self.get("/videos/11111111111/playback", phone).json["sources"][0]["url"]
        path = f"/me/sessions/{devices[2]['id']}"
        for headers, status in ((other_account, 404), (app, 403), (phone, 409)):
            self.assertEqual(self.send(path, method="DELETE", headers=headers).status_code, status)
        self.assertEqual(self.send(path, method="DELETE").status_code, 204)
        self.assertEqual(self.send(path, method="DELETE").status_code, 404)
        self.assertEqual(self.get("/me", phone).status_code, 401)
        self.assertEqual(self.remote.get(url).status_code, 401)
        self.assertEqual(self.get("/me", app).status_code, 200)
        self.assertEqual(self.get("/me", desktop).status_code, 200)
        self.assertEqual(len(self.get("/me/sessions").json["items"]), 2)

    def test_older_sessions_survive_device_migration(self):
        with self.app.app_context(), database() as db:
            db.execute("DROP TABLE session_devices")
        backend = create_api_app(self.app.config.copy())
        self.remote = backend.test_client(use_cookies=False)
        legacy = self.get("/me/sessions").json["items"][0]
        self.assertEqual(legacy["kind"], "unknown")
        self.assertIsNone(legacy["created"])
        self.assertTrue(legacy["current"])
        self.assertEqual(self.send("/auth/logout").status_code, 204)
        with backend.app_context():
            self.assertIsNone(database().execute("SELECT * FROM session_devices").fetchone())

    def test_invalid_device_labels_do_not_create_an_account(self):
        with self.app.app_context(), database() as db:
            db.execute("UPDATE settings SET signup = 'open'")
        for name in ("", "x" * 81, "some\nthing", [], 0):
            data = dict(credentials("device"), mode="open", device=name)
            self.assertEqual(self.send("/auth/signup", data, headers={}).status_code, 400)
        user = self.register("device", "open", device="Tablet")
        self.assertEqual(self.get("/me/sessions", user).json["items"][0]["name"], "Tablet")

    def test_setup_login_logout_and_media(self):
        self.assertEqual(self.get("/info", {}).json["signup"], "closed")
        self.assertEqual(self.send("/auth/signup", {**credentials("other"), "mode": "setup"}).status_code, 403)
        self.assertTrue(self.get("/me").json["admin"])
        self.assertEqual(self.login("unknown").status_code, 401)
        session = self.login("owner")
        self.assertNotIn("Set-Cookie", session.headers)
        token = session.json["token"]
        self.assertIn("expires", session.json)
        self.assertTrue(token.startswith("ms_"))
        self.headers = {"Authorization": "Bearer " + token}
        with self.app.app_context():
            self.assertTrue(database().execute("SELECT 1 FROM sessions WHERE digest = ?", (digest(token),)).fetchone())
        folder = self.root / "yt11111111111"
        folder.mkdir()
        (folder / "yt11111111111.webm").write_bytes(b"video")
        link = self.get("/videos/11111111111/playback").json["sources"][0]["url"]
        self.assertNotIn(token, link)
        path, ticket = link.split("?ticket=")
        device = self.get("/me/sessions").json["items"][0]
        with self.app.app_context():
            signer = media_signer()
            key, video, asset = signer.loads(ticket)
            self.assertEqual(key, f"device:{device['id']}")
            old_link = path + "?ticket=" + signer.dumps([digest(token).hex(), video, asset])
        self.assertLess(len(link), len(old_link))
        with self.remote.get(old_link) as response:
            self.assertEqual(response.data, b"video")
        with self.remote.get(link, headers={"Range": "bytes=0-1"}) as response:
            self.assertEqual(response.data, b"vi")
        self.assertEqual(self.send("/auth/logout").status_code, 204)
        self.assertEqual(self.remote.get(link).status_code, 401)
        self.assertEqual(self.remote.get(old_link).status_code, 401)
        self.assertEqual(self.get("/me").status_code, 401)
        self.assertEqual(self.get("/me", self.owner).status_code, 200)

    def test_account_changes_revoke_sessions_and_apps(self):
        self.assertEqual(self.send("/me/password", credentials("owner") | {"current": PASSWORD},
                                   "PUT").status_code, 400)
        change = {"password": "changed password", "confirm": "changed password", "current": PASSWORD}
        self.assertEqual(self.send("/me/password", change, "PUT").status_code, 403)
        self.assertEqual(self.send("/me", {"days": 0, "confirm": "delete", "current": PASSWORD},
                                   "DELETE").status_code, 403)
        member = self.headers = self.member()
        app = self.token()
        self.assertEqual(self.send("/me/password", change, "PUT").status_code, 204)
        for revoked in (member, app):
            self.assertEqual(self.get("/me", revoked).status_code, 401)
        self.headers = {"Authorization": "Bearer " + self.login("member", change["password"]).json["token"]}
        delete = {"confirm": "delete", "current": change["password"]}
        for days in (True, -1, 366, None):
            self.assertEqual(self.send("/me", dict(delete, days=days), "DELETE").status_code, 400)
        self.assertTrue(self.send("/me", dict(delete, days=2), "DELETE").json["deadline"])
        self.assertEqual(self.get("/me").status_code, 401)
        restored = self.login("member", change["password"]).json
        self.assertTrue(restored["restored"])
        self.headers = {"Authorization": "Bearer " + restored["token"]}
        self.assertIsNone(self.send("/me", dict(delete, days=0), "DELETE").json["deadline"])
        self.assertEqual(self.login("member", change["password"]).status_code, 401)

    def test_scoped_tokens_and_live_permissions(self):
        app = self.token(["comments:read", "downloads:write"])
        for path in ("/me/tokens", "/me/appearance", "/me/search", "/me/export", "/admin/origins"):
            self.assertEqual(self.get(path, app).status_code, 403)
        self.assertEqual(self.send("/me/tokens", {"name": "new"}, headers=app).status_code, 403)
        self.assertEqual(self.send("/me/tokens", {"name": "new", "scopes": ["session"]}).status_code, 403)
        self.assertEqual(self.get("/me/tokens").json["items"][0]["name"], "TV")
        self.assertNotIn(app["Authorization"].split()[1], self.get("/me/tokens").text)
        self.assertEqual(self.send("/me/tokens/1", method="DELETE").status_code, 204)
        self.assertEqual(self.get("/me", app).status_code, 401)
        self.headers = self.member()
        css = {"css": "body { color: red }"}
        self.assertEqual(self.send("/me/appearance", css, "PUT").status_code, 204)
        self.assertEqual(self.get("/me/appearance").json["css"], css["css"])
        self.assertEqual(self.get("/me/export").json["preferences"]["custom_css"], css["css"])
        self.assertEqual(self.send("/admin/origins", {"origins": []}, "PUT").status_code, 403)
        with self.app.app_context(), database() as db:
            db.execute("UPDATE categories SET watch=0, custom_css=0")
        self.assertEqual(self.get("/me/export").status_code, 200)
        self.assertFalse(self.get("/me").json["admin"])
        self.assertEqual(self.get("/videos").status_code, 403)
        self.assertEqual(self.get("/me/appearance").status_code, 403)
        self.assertEqual(self.send("/me/appearance", css, "PUT").status_code, 403)
        self.assertEqual(self.send("/auth/logout").status_code, 204)

    def test_signup_modes_and_rate_limit(self):
        with self.app.app_context(), database() as db:
            db.execute("UPDATE settings SET signup = 'approval'")
        data = {**credentials("member"), "mode": "approval"}
        self.assertEqual(self.send("/auth/signup", data).status_code, 202)
        self.assertEqual(self.login("member").status_code, 401)
        with self.app.app_context(), database() as db:
            db.execute("UPDATE settings SET signup = 'invite'")
            db.execute("INSERT INTO invites(digest) VALUES (?)", (digest("invite"),))
        self.assertEqual(self.send("/auth/signup", dict(data, username="other")).status_code, 400)
        self.assertEqual(self.get("/me", self.register("other", "invite", invite="invite")).status_code, 200)
        with patch("backend.api.identity.accept_attempt", return_value=False):
            response = self.login("owner")
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers["Retry-After"], "60")

    def test_origin_changes_are_atomic_and_do_not_enable_cookie_access(self):
        valid = "https://example.org"
        self.assertEqual(self.send("/admin/origins", {"origins": [valid]}, "PUT").status_code, 204)
        for value in ("*", [valid, "http://invalid.example"], [None], [{}]):
            self.assertEqual(self.send("/admin/origins", {"origins": value}, "PUT").status_code, 400)
        self.assertEqual(self.get("/admin/origins").json, {"origins": [valid]})
        response = self.remote.options(ROOT + "/me/export", headers={"Origin": valid})
        self.assertNotIn("X-CSRF-Token", response.headers["Access-Control-Allow-Headers"])
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)

    def test_session_expiration_and_bad_json(self):
        for path, payload in (("/me/tokens", {"name": "TV", "scopes": [{}]}),
                              ("/auth/login", {"username": "owner", "password": []}),
                              ("/auth/signup", {"username": "admin", "admin": True})):
            self.assertEqual(self.send(path, payload).status_code, 400)
        with self.app.app_context(), database() as db:
            db.execute("UPDATE sessions SET expires = CURRENT_TIMESTAMP")
        self.assertEqual(self.get("/me").status_code, 401)
        self.assertEqual(self.get("/me/export").status_code, 401)

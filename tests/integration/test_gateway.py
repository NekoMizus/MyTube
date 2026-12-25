"""Check the website and API against the same disposable library."""

from functools import cached_property
import re
from unittest.mock import Mock, patch

from backend.accounts import database
from diagnostics import instrument
from api_support import PASSWORD, ROOT, SessionTest, credentials
from support import SignedInTest, csrf, login, post, signup, website_for
from test_api_views import VIDEO, WATCH, ViewFixture
from test_channels import page_data


class BrowserSessions(SessionTest):
    @cached_property
    def browser(self):
        return website_for(self.app).test_client()

    def test_website_login_requires_csrf_and_never_returns_a_bearer_secret(self):
        login_url = ROOT + "/auth/login"
        data = {"username": "owner", "password": PASSWORD}
        guest = csrf(self.browser, "/login")
        for headers in ({"X-CSRF-Token": ""}, {"X-CSRF-Token": "bad"}, {**self.owner, "X-CSRF-Token": guest}):
            result = self.browser.post(login_url, json=data, headers=headers)
            self.assertEqual(result.status_code, 403)
            self.assertNotIn("token", result.json)
        login_result = self.browser.post(login_url, json=data, headers={"X-CSRF-Token": guest})
        self.assertEqual(login_result.status_code, 200)
        self.assertIn("HttpOnly", login_result.headers["Set-Cookie"])
        self.assertEqual(set(login_result.json), {"expires", "restored"})
        self.assertEqual(self.browser.get("/settings").status_code, 200)
        self.assertEqual(self.browser.get(ROOT + "/me", headers={"X-CSRF-Token": guest}).status_code, 403)
        header = {"X-CSRF-Token": csrf(self.browser)}
        self.assertEqual(self.browser.get(ROOT + "/me", headers=header).json["username"], "owner")
        self.assertEqual(self.browser.post(ROOT + "/auth/logout", headers=header).status_code, 204)
        self.assertEqual(self.browser.get("/settings").status_code, 302)

    def test_website_signup_and_password_change_rotate_cookies_and_revoke_mobile_sessions(self):
        with self.app.app_context(), database() as db:
            db.execute("UPDATE settings SET signup = 'open'")
        headers = {"X-CSRF-Token": csrf(self.browser, "/signup")}
        result = self.browser.post(ROOT + "/auth/signup", json=dict(credentials("browser"), mode="open"),
                                  headers=headers)
        self.assertEqual(result.status_code, 201)
        self.assertNotIn("token", result.json)
        mobile = {"Authorization": "Bearer " + self.login("browser").json["token"]}
        old = csrf(self.browser)
        data = {"current": PASSWORD, "password": "new password 123", "confirm": "new password 123"}
        changed = self.browser.put(ROOT + "/me/password", json=data, headers={"X-CSRF-Token": old})
        self.assertEqual(changed.status_code, 204)
        self.assertEqual(self.browser.get("/settings").status_code, 302)
        self.assertNotEqual(csrf(self.browser, "/login"), old)
        self.assertEqual(login(self.browser, "browser", data["password"]).status_code, 302)
        self.assertEqual(self.get("/me", mobile).status_code, 401)
        self.assertEqual(self.browser.get("/settings").status_code, 200)

    def test_credentials_do_not_cross_requests_in_one_app_context(self):
        member = self.member()
        login(self.browser, "owner")
        header = {"X-CSRF-Token": csrf(self.browser)}
        self.remote = self.browser.application.test_client(use_cookies=False)
        with self.browser.application.app_context():
            self.assertEqual(self.get("/me", member).json["username"], "member")
            self.assertEqual(self.browser.get(ROOT + "/me", headers=header).json["username"], "owner")
            self.assertEqual(self.remote.get("/settings").status_code, 302)
            self.assertEqual(self.get("/me", {}).status_code, 401)

    def test_cookie_requires_explicit_csrf_and_never_overrides_bearer(self):
        login(self.browser, "owner")
        member = self.member()
        csrf_header = {"X-CSRF-Token": csrf(self.browser)}
        for headers, code in (({}, 401), ({"X-CSRF-Token": "wrong"}, 403),
                              ({**csrf_header, "Authorization": "bad"}, 401)):
            response = self.browser.put(ROOT + "/me/search", json={"layout": "tabbed"}, headers=headers)
            self.assertEqual(response.status_code, code)
        self.assertEqual(self.get("/me/search").json["layout"], "side-by-side")
        self.assertEqual(self.browser.put(ROOT + "/me/search", json={"layout": "tabbed"},
                                         headers=csrf_header).status_code, 204)
        self.assertEqual(self.get("/me/search").json["layout"], "tabbed")
        self.assertEqual(self.send("/me/search", {"layout": "sequential"}, "PUT").status_code, 204)
        self.assertEqual(self.browser.get(ROOT + "/me/search", headers=csrf_header).json["layout"], "sequential")
        result = self.browser.get(ROOT + "/me", headers={**csrf_header, **member})
        self.assertEqual(result.json["username"], "member")
        self.assertEqual(self.browser.post(ROOT + "/auth/logout", headers=member).status_code, 204)
        self.assertEqual(self.browser.get("/settings").status_code, 200)
        self.assertEqual(self.get("/me", member).status_code, 401)


class BrowserViews(ViewFixture):
    @cached_property
    def browser(self):
        return website_for(self.app).test_client()

    @patch("diagnostics.diagnostic_log")
    def test_lan_checks_isolate_downloads_but_measure_the_real_gateway(self, log):
        self.assertEqual(self.browser.get("/diagnostics").status_code, 404)
        web = website_for(self.app)
        instrument(web, 5000)
        browser = web.test_client()
        transport = Mock(wraps=web.extensions["api_transport"])
        with patch.dict(web.extensions, api_transport=transport):
            self.assertEqual(browser.get("/diagnostics", buffered=True).status_code, 200)
            self.assertEqual(len(browser.get("/diagnostics/download").data), 1_000_000)
            transport.assert_not_called()
            info = browser.get(ROOT + "/info", headers={"X-MyTube-Probe": "a1b2c3d4"})
            self.assertEqual(info.json["server"], "MyTube")
            self.assertEqual(info.headers["X-MyTube-Request-Id"], "a1b2c3d4")
            transport.assert_called_once()
        link = "/media/" + VIDEO + "/preview"
        self.assertEqual(browser.get(link, buffered=True).status_code, 401)
        login(browser, "owner")
        with browser.get(link, headers={"Range": "bytes=1-3"}) as media:
            self.assertEqual(media.status_code, 206)
            self.assertEqual(media.data, b"ide")
        self.assertIn("status=206", log.call_args.args[1])

    def test_gateway_exposes_the_same_spec_and_only_the_website_uses_cookies(self):
        api_spec = self.get("/openapi.json", {})
        self.assertEqual(api_spec.json, self.browser.get(ROOT + "/openapi.json").json)
        login(self.browser, "owner")
        self.assertEqual(self.get("/me/sessions").json["items"][1]["name"], "MyTube website")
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


class BrowserTokens(SignedInTest):
    def test_guest_pages_and_browser_credentials(self):
        guest = self.web.test_client(use_cookies=False)
        self.assertEqual(guest.get("/api/docs").status_code, 200)
        self.assertFalse(guest.get("/missing").is_json)
        self.assertEqual(guest.get("/watch").status_code, 302)
        for headers in ({}, {"Authorization": "Bearer bad"}):
            response = self.client.get(ROOT + "/me", headers=headers)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    def test_issued_token_only_appears_once_and_cannot_open_pages(self):
        result = post(self.client, "/settings/api", name="Example", days=1)
        self.assertEqual(result.status_code, 200)
        token = re.search('value="(mt_[a-zA-Z0-9_-]+)"', result.text)[1]
        self.assertNotIn(token, self.client.get("/settings/api").text)
        self.assertNotIn(token, post(self.client, "/settings/export").text)
        self.assertEqual(self.client.post("/settings/api", data={"name": "x"}).status_code, 403)
        self.assertEqual(post(self.client, "/settings/api", name="test", scope="admin").status_code, 403)
        guest = self.web.test_client(use_cookies=False)
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(guest.get("/settings", headers=headers).status_code, 302)
        self.assertEqual(guest.get(ROOT + "/me", headers=headers).status_code, 200)
        post(self.client, "/settings/api/1/revoke")
        self.assertEqual(guest.get(ROOT + "/me", headers=headers).status_code, 401)

    def test_origin_settings_apply_to_api_only(self):
        site = "http://127.0.0.1:8000"
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "member", "open")
        self.assertEqual(post(member, "/settings/api/origins", origins=site).status_code, 403)
        post(self.client, "/settings/api/origins", origins=site + "\nhttps://trusted.example")
        post(self.client, "/settings/api/origins", origins="*")
        headers = {"Origin": site}
        allowed = "Access-Control-Allow-Origin"
        self.assertNotIn(allowed, self.client.get("/settings", headers=headers).headers)
        self.assertEqual(self.client.get(ROOT + "/playlists", headers=headers).headers[allowed], site)

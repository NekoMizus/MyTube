from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import re
import sqlite3
from unittest.mock import patch

from backend.app import create_api_app
from support import AppTest, PASSWORD, SignedInTest, credentials, csrf, login, post, signup, website_for


class SetupTest(AppTest):
    def test_first_account_is_exclusive_even_with_concurrent_submissions(self):
        self.assertIn("/signup", self.client.get("/").location)
        clients = [self.web.test_client() for _ in range(2)]
        tokens = [csrf(client, "/signup") for client in clients]

        def create(index):
            return clients[index].post("/signup", data={
                **credentials(f"owner{index}"), "mode": "setup", "csrf": tokens[index],
            })

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(create, [0, 1]))
        self.assertEqual(sum(response.status_code == 302 for response in results), 1)
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(db.execute("SELECT id, category_id FROM users").fetchall(), [(1, None)])
        for i, response in enumerate(results):
            panel = clients[i].get("/settings/users")
            self.assertEqual(panel.status_code, 200 if response.status_code == 302 else 302)

    def test_setup_validation_and_csrf(self):
        self.assertEqual(self.client.post("/signup", data=credentials("owner")).status_code, 403)
        for fields in ({"username": "a b"}, {"password": "short"}, {"confirm": "other"}):
            form = {**credentials("owner"), **fields, "mode": "setup", "csrf": csrf(self.client, "/signup")}
            response = self.client.post("/signup", data=form)
            self.assertIn(b'role="alert"', response.data)
            self.assertNotIn(PASSWORD.encode(), response.data)
        self.assertIn(b"Create your admin account", self.client.get("/signup").data)


class AccountsTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.guest = self.web.test_client()
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)

    def policy(self, mode, category=1):
        result = post(self.client, "/settings/signups", signup=mode, category=category)
        self.assertEqual(result.status_code, 302)

    def invite(self):
        response = post(self.client, "/settings/invites")
        self.assertIn("no-store", response.headers["Cache-Control"])
        return re.search(rb'readonly value="([^"]+)"', response.data)[1].decode()

    def test_closed_blocks_signup_but_admin_can_create_member(self):
        self.assertIn(b"Signups are closed", self.guest.get("/signup").data)
        response = self.guest.post("/signup", data={
            **credentials("user"), "csrf": csrf(self.guest, "/login"), "mode": "open",
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(post(self.client, "/settings/users/new", **credentials("user"),
                              category=1, admin=1).status_code, 302)
        self.assertEqual(login(self.guest, "USER").status_code, 302)
        self.assertIn(b"Members", self.guest.get("/settings").data)
        self.assertEqual(self.guest.get("/settings/users").status_code, 403)

    def test_open_signup_ignores_supplied_privileges_and_prevents_duplicates(self):
        self.policy("open")
        result = signup(self.guest, "Member", "open", admin="1", category=99, download=1)
        self.assertEqual(result.status_code, 302)
        home = self.guest.get("/")
        self.assertNotIn(b'id="create"', home.data)
        self.assertNotIn(b"Admin panel", home.data)
        self.assertNotIn(b"Admin panel", self.guest.get("/settings").data)
        self.assertIn(b"unavailable", signup(self.web.test_client(), "meMber", "open").data)
        for page in ("users", "signups", "users/new", "users/1", "categories", "categories/1"):
            self.assertEqual(self.guest.get("/settings/" + page).status_code, 403)
        for action in ("signups", "users/new", "users/2", "categories/new", "categories/1",
                       "categories/1/delete", "requests/1", "invites", "invites/1/revoke"):
            self.assertEqual(post(self.guest, "/settings/" + action).status_code, 403)
        self.assertEqual(self.db.execute("SELECT signup FROM settings").fetchone()[0], "open")

    def test_approval_keeps_requests_out_of_accounts_and_rejection_releases_name(self):
        self.policy("approval")
        self.assertEqual(signup(self.guest, "member", "approval").status_code, 302)
        self.assertIn(b"Request sent", self.guest.get("/login").data)
        self.assertIn(b"Incorrect", login(self.guest, "member").data)
        self.assertEqual(self.db.execute("SELECT count(*) FROM users").fetchone(), (1,))
        self.assertNotEqual(self.db.execute("SELECT password_hash FROM requests").fetchone()[0], PASSWORD)
        self.assertIn(b"unavailable", signup(self.guest, "MEMBER", "approval").data)
        self.assertIn(b"1 pending request", self.client.get("/settings/signups").data)
        self.assertIn(b"Pending requests (1)", self.client.get("/settings/users").data)
        self.assertEqual(post(self.client, "/settings/requests/1", decision="reject").status_code, 302)
        self.assertEqual(signup(self.guest, "member", "approval").status_code, 302)
        self.policy("closed")
        self.assertEqual(post(self.client, "/settings/requests/2", decision="approve").status_code, 403)
        self.policy("approval")
        self.assertEqual(post(self.client, "/settings/requests/2", decision="approve").status_code, 302)
        self.assertEqual(post(self.client, "/settings/requests/2", decision="approve").status_code, 404)
        self.assertEqual(self.db.execute("SELECT count(*) FROM requests").fetchone(), (0,))
        self.assertEqual(login(self.guest, "member").status_code, 302)

    def test_single_use_invite_and_rollback_on_duplicate(self):
        self.policy("invite")
        code = self.invite()
        self.assertNotIn(code.encode(), self.client.get("/settings/signups").data)
        self.assertIn(b"invalid", signup(self.guest, "member", "invite").data)
        self.assertIn(b"unavailable", signup(self.guest, "owner", "invite", invite=code).data)
        self.assertEqual(signup(self.guest, "member", "invite", invite=code).status_code, 302)
        self.assertIn(b"invalid", signup(self.web.test_client(), "other", "invite", invite=code).data)
        self.assertEqual(self.db.execute("SELECT count(*) FROM invites").fetchone(), (0,))

    def test_expired_and_revoked_invites(self):
        self.policy("invite")
        code = self.invite()
        self.assertEqual(post(self.client, "/settings/invites/1/revoke").status_code, 302)
        self.assertIn(b"invalid", signup(self.guest, "member", "invite", invite=code).data)
        code = self.invite()
        with self.db:
            self.db.execute("UPDATE invites SET expires = datetime('now', '-1 second')")
        self.assertIn(b"invalid", signup(self.guest, "member", "invite", invite=code).data)

    def test_immutable_admin_even_when_category_is_changed(self):
        self.assertNotIn(b'href="/settings/users/1"', self.client.get("/settings/users").data)
        self.assertEqual(self.client.get("/settings/users/1").status_code, 403)
        self.assertEqual(post(self.client, "/settings/users/1", category=1, watch="deny",
                              download="deny", comments="deny").status_code, 403)
        self.assertEqual(post(self.client, "/settings", current=PASSWORD,
                              **credentials("owner", "another password")).status_code, 403)
        for sql in ("UPDATE users SET username='edited' WHERE id=1", "DELETE FROM users WHERE id=1"):
            with self.assertRaises(sqlite3.IntegrityError), self.db:
                self.db.execute(sql)
        self.assertEqual(post(self.client, "/settings/categories/1", name="Guests").status_code, 302)
        self.assertIn(b'id="create"', self.client.get("/").data)
        self.assertEqual(login(self.guest, "owner").status_code, 302)
        self.assertEqual(self.guest.get("/settings/signups").status_code, 200)

    def test_sessions_persist_across_restart_and_logout_revokes_cookie(self):
        self.assertEqual(self.guest.get("/media/11111111111/test.webm").status_code, 401)
        redirect = self.guest.get("/watch?v=11111111111&t=12")
        self.assertIn("/login", redirect.location)
        token = csrf(self.guest, redirect.location)
        signed_in = self.guest.post(redirect.location, data={**credentials("owner"), "csrf": token})
        self.assertEqual(signed_in.location, "/watch?v=11111111111&t=12")
        self.assertIn("HttpOnly", signed_in.headers["Set-Cookie"])
        self.assertIn("SameSite=Lax", signed_in.headers["Set-Cookie"])
        self.assertEqual(self.guest.post("/logout", data={"csrf": token}).status_code, 403)
        cookie = self.guest.get_cookie("mytube")
        second_app = website_for(create_api_app(self.app.config.copy())).test_client()
        second_app.set_cookie("mytube", cookie.value)
        self.assertEqual(second_app.get("/settings/signups").status_code, 200)
        self.assertEqual(post(self.guest, "/logout").status_code, 302)
        self.assertIn("/login", second_app.get("/settings").location)
        self.assertIn("/login", self.guest.get("/").location)

    def test_member_password_change_invalidates_other_sessions(self):
        self.policy("open")
        signup(self.guest, "member", "open")
        other = self.web.test_client()
        login(other, "member")
        new = credentials("member", "different password")
        self.assertIn(b"Incorrect", post(self.guest, "/settings", current="wrong", **new).data)
        self.assertEqual(post(self.guest, "/settings", current=PASSWORD, **new).status_code, 302)
        self.assertIn("/login", self.guest.get("/settings").location)
        self.assertIn(b"Password changed", self.guest.get("/login").data)
        self.assertIn("/login", other.get("/settings").location)
        self.assertIn(b"Incorrect", login(other, "member").data)
        self.assertEqual(login(other, "member", new["password"]).status_code, 302)

    def test_password_attempt_limit_applies_across_sessions_and_expires(self):
        with patch("backend.auth.generate_password_hash") as hash_unknown:
            # Initial setup used one attempt from this address.
            for _ in range(19):
                self.assertEqual(login(self.guest, "unknown").status_code, 200)
            result = login(self.web.test_client(), "unknown")
            self.assertEqual(result.status_code, 429)
            self.assertEqual(hash_unknown.call_count, 19)
        with self.db:
            self.db.execute("UPDATE auth_attempts SET attempted = datetime('now', '-2 minutes')")
        self.assertEqual(login(self.guest, "owner").status_code, 302)

    def test_invalid_settings_and_missing_csrf_cannot_change_policy(self):
        url = "/settings/signups"
        data = {"signup": "open", "category": 1}
        self.assertEqual(self.client.post(url, data=data).status_code, 403)
        self.assertEqual(post(self.client, url, signup="invalid", category=1).status_code, 400)
        self.assertIn(b"no longer exists", post(self.client, url, signup="open", category=777).data)
        self.assertIn(b"Signups are closed", self.guest.get("/signup").data)
        login_url = "/login?next=//example.com"
        result = self.guest.post(login_url, data={**credentials("owner"), "csrf": csrf(self.guest, login_url)})
        self.assertEqual(result.location, "/")

    @patch("backend.app.download")
    def test_permissions_apply_to_existing_sessions_and_direct_requests(self, download):
        video_id = "Abc-d_12345"
        folder = self.root / ("yt" + video_id)
        folder.mkdir()
        base = folder / folder.name
        base.with_suffix(".webm").write_bytes(b"video")
        base.with_suffix(".comments.json").write_text('[{"id":"1","text":"restricted comment"}]')
        media = f"/media/{video_id}/{base.name}.webm"
        route = "/watch/download/" + video_id
        member = self.guest
        self.policy("open")
        signup(member, "user", "open")
        headers = {"X-MyTube": "watch", "X-CSRF-Token": csrf(member)}
        page = member.get("/watch")
        self.assertNotIn(b"download.js", page.data)
        self.assertIn(b"restricted comment", page.data)
        self.assertNotIn(b"watch-form", member.get("/").data)
        self.assertEqual(member.get("/watch?v=11111111111").status_code, 403)
        self.assertEqual(member.post(route, headers=headers).status_code, 403)
        download.assert_not_called()

        edit = "/settings/users/2"
        self.assertEqual(post(self.client, edit, category=1, watch="inherit",
                              download="allow", comments="deny").status_code, 302)
        page = member.get("/watch")
        self.assertIn(b"download.js", page.data)
        self.assertNotIn(b"restricted comment", page.data)
        self.assertEqual(member.get("/watch", headers={"Accept": "application/json"}).json["comments"], [])
        self.assertNotIn(b'id="comments"', page.data)
        self.assertEqual(member.post(route, headers=headers).status_code, 204)
        download.assert_called_once_with(folder)

        post(self.client, "/settings/categories/1", name="Restricted", comments="on")
        for url in ("/", "/watch", media):
            self.assertEqual(member.get(url).status_code, 403)
        self.assertEqual(member.get(media, headers={"Range": "bytes=0-1"}).status_code, 403)
        self.assertEqual(member.post(route, headers=headers).status_code, 403)
        self.assertEqual(member.get("/settings").status_code, 200)
        post(self.client, edit, category=1, watch="allow", download="inherit", comments="inherit")
        with member.get(media) as result:
            self.assertEqual(result.data, b"video")
        self.assertIn(b"restricted comment", member.get("/watch").data)
        self.assertEqual(member.post(route, headers=headers).status_code, 403)
        download.assert_called_once()

    def test_default_category_reassignment_and_delete_guards(self):
        response = post(self.client, "/settings/categories/new", name="Collectors", watch="on", download="on")
        self.assertEqual(response.status_code, 302)
        self.policy("open", category=2)
        signup(self.guest, "user", "open")
        self.assertIn(b"Collectors", self.guest.get("/settings").data)
        self.assertIn(b'id="create"', self.guest.get("/").data)
        self.assertIn(b"Collectors", self.client.get("/settings/users/2").data)
        delete = "/settings/categories/2/delete"
        post(self.client, delete)
        self.assertIn(b"in use", self.client.get("/settings/categories").data)
        self.policy("closed")
        post(self.client, delete)
        self.assertIn(b"in use", self.client.get("/settings/categories").data)
        edit = "/settings/users/2"
        self.assertEqual(post(self.client, edit, category=1, watch="bad",
                              download="allow", comments="deny").status_code, 400)
        self.assertIn(b"Collectors", self.guest.get("/settings").data)
        self.assertEqual(post(self.client, edit, category=1, watch="inherit",
                              download="inherit", comments="inherit").status_code, 302)
        self.assertNotIn(b'id="create"', self.guest.get("/").data)
        self.assertEqual(post(self.client, delete).status_code, 302)
        self.assertNotIn(b"Collectors", self.client.get("/settings/categories").data)

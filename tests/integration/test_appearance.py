from backend.app import create_api_app
from backend.auth import MAX_CSS_LENGTH
from support import SignedInTest, login, post, signup, website_for


class AppearanceTest(SignedInTest):
    editor = "/settings/appearance"
    sheet = "/settings/custom.css"
    policy = "/settings/categories/custom-css"
    css = ":root { --bg: #123456; }"

    def setUp(self):
        super().setUp()
        post(self.client, "/settings/signups", signup="open", category=1)
        self.member = self.web.test_client()
        signup(self.member, "viewer", "open")

    def override(self, value, category=1):
        response = post(self.client, "/settings/users/2", category=category, watch="inherit",
                        download="inherit", comments="inherit", custom_css=value)
        self.assertEqual(response.status_code, 302)

    def check_denied(self, client):
        self.assertNotIn(self.editor, client.get("/settings").text)
        self.assertNotIn(self.sheet, client.get("/").text)
        self.assertEqual(client.get(self.editor).status_code, 403)
        self.assertEqual(client.get(self.sheet).status_code, 403)
        self.assertEqual(post(client, self.editor, css="body {}").status_code, 403)

    def test_styles_are_private_and_never_inserted_as_html(self):
        markup = '</textarea></style><script>throw 1</script>'
        css = self.css + f'\n/* {markup} */'
        self.assertIn(self.editor, self.member.get("/settings").text)
        self.assertNotIn(self.sheet, self.member.get("/").text)
        self.assertEqual(post(self.member, self.editor, css=css, user_id=1).location, self.editor)
        editor = self.member.get(self.editor).text
        self.assertIn("&lt;/textarea&gt;", editor)
        self.assertNotIn(markup, editor)
        self.assertNotIn(self.sheet, editor)
        self.assertNotIn(self.sheet, self.member.get("/settings").text)
        for path in ("/", "/watch", "/playlist"):
            page = self.member.get(path).text
            self.assertIn(f'href="{self.sheet}"', page)
            self.assertNotIn(markup, page)
        folder = self.root / "yt11111111111"
        folder.mkdir()
        (folder / "yt11111111111.webm").write_bytes(b"video")
        page = self.member.get("/watch").text
        self.assertLess(page.index("player.css"), page.index(self.sheet))
        response = self.member.get(self.sheet)
        self.assertEqual(response.text, css)
        self.assertEqual(response.mimetype, "text/css")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.client.get(self.sheet + "?user_id=2").text, "")
        self.assertNotIn(self.css, self.client.get(self.editor).text)
        self.assertNotIn(self.css, self.client.get("/settings/logs").text)
        self.assertEqual(self.web.test_client().get(self.sheet).status_code, 401)

    def test_save_validation_restart_and_reset(self):
        css = "/*" + "★" * (MAX_CSS_LENGTH - 4) + "*/"
        self.assertEqual(post(self.member, self.editor, css=css).status_code, 302)
        self.assertEqual(self.member.post(self.editor, data={"css": ""}).status_code, 403)
        self.assertEqual(post(self.member, self.editor).status_code, 400)
        for invalid in (css + "x", "abc\0def"):
            self.assertIn('role="alert"', post(self.member, self.editor, css=invalid).text)
        self.assertEqual(self.member.get(self.sheet).text, css)
        post(self.member, self.editor, css=self.css)
        other = website_for(create_api_app(self.app.config.copy())).test_client()
        login(other, "viewer")
        self.assertEqual(other.get(self.sheet).text, self.css)
        self.assertEqual(post(other, self.editor, css=" \r\n").status_code, 302)
        self.assertEqual(self.member.get(self.sheet).text, "")
        self.assertNotIn(self.sheet, self.member.get("/").text)

    def test_category_and_individual_changes_affect_existing_sessions(self):
        post(self.member, self.editor, css=self.css)
        post(self.client, "/settings/categories/1", name="Members", watch="on")
        self.check_denied(self.member)
        self.override("allow")
        self.assertEqual(self.member.get(self.sheet).text, self.css)
        self.assertIn("Custom permissions", self.client.get("/settings/users").text)
        post(self.client, "/settings/categories/new", name="Designers", watch="on", custom_css="on")
        self.override("deny", category=2)
        self.check_denied(self.member)
        self.override("inherit", category=2)
        self.assertEqual(self.member.get(self.sheet).text, self.css)
        self.override("inherit", category=1)
        self.check_denied(self.member)
        self.assertEqual(self.client.get(self.editor).status_code, 200)

    def test_global_disable_overrides_all_grants_and_keeps_styles(self):
        self.assertEqual(post(self.member, self.policy, enabled=0).status_code, 403)
        self.assertEqual(self.client.post(self.policy, data={"enabled": 0}).status_code, 403)
        self.assertEqual(post(self.client, self.policy, enabled="invalid").status_code, 400)
        self.override("allow")
        post(self.client, self.editor, css="header { color: gold }")
        post(self.member, self.editor, css=self.css)
        self.assertEqual(post(self.client, self.policy, enabled=0).status_code, 302)
        self.check_denied(self.member)
        self.check_denied(self.client)
        self.assertIn("Enable site-wide", self.client.get("/settings/categories").text)
        self.assertEqual(post(self.client, self.policy, enabled=1).status_code, 302)
        self.assertEqual(self.member.get(self.sheet).text, self.css)
        self.assertEqual(self.client.get(self.sheet).text, "header { color: gold }")

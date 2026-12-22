import json

from support import SignedInTest, post, signup


class SidebarTest(SignedInTest):
    def test_full_navigation_on_library_and_settings_pages(self):
        for path in ("/", "/watch", "/playlist", "/playlist?yt=PL123", "/settings",
                     "/settings/appearance", "/settings/users"):
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.text.count('id="nav"'), 1)
                self.assertEqual(page.text.count('id="drawer"'), 1)
                self.assertEqual(page.text.count('<nav id="sidebar"'), 1)
                sidebar = page.text.split('<nav id="sidebar"', 1)[1].split("</nav>", 1)[0]
                for link in ("/", "/?feed=subscriptions", "/?feed=history", "/playlist",
                             "/?feed=saved", "/?feed=liked", "/?feed=downloads", "/watch",
                             "/settings", "/settings/signups"):
                    self.assertIn(f'href="{link}"', sidebar)
                self.assertIn('id="channels"', sidebar)
                self.assertIn('id="help"', sidebar)

    def test_channels_without_ids_and_access_to_metadata_only_channels(self):
        for key, channel in (("11111111111", "Local"), ("22222222222", "Local"), ("33333333333", "Remote")):
            folder = self.root / ("yt" + key)
            folder.mkdir()
            base = folder / folder.name
            info = {"channel": channel, "uploader_id": "@" + channel, "title": "Video title"}
            if channel == "Local":
                base.with_suffix(".webm").touch()
            else:
                info["channel_id"] = "UC" + "r" * 22
            base.with_suffix(".info.json").write_text(json.dumps(info))
        post(self.client, "/settings/signups", signup="open", category=1)
        viewer = self.app.test_client()
        signup(viewer, "viewer", "open")
        for path in ("/playlist", "/settings"):
            with self.subTest(path=path):
                self.assertIn("@Remote", self.client.get(path).text)
                html = viewer.get(path).text
                self.assertEqual(html.count("@Local"), 1)
                self.assertNotIn("@Remote", html)
                self.assertNotIn("Video title", html)

    def test_library_navigation_requires_access(self):
        visitor = self.app.test_client()
        self.assertNotIn('id="sidebar"', visitor.get("/login").text)
        post(self.client, "/settings/signups", signup="open", category=1)
        signup(visitor, "viewer", "open")
        denied = visitor.get("/watch?v=11111111111")
        self.assertEqual(denied.status_code, 403)
        self.assertIn('id="sidebar"', denied.text)
        self.assertNotIn('Admin panel', denied.text)
        post(self.client, "/settings/categories/1", name="Restricted")
        for path in ("/", "/settings"):
            with self.subTest(path=path):
                page = visitor.get(path)
                self.assertNotIn('id="nav"', page.text)
                self.assertNotIn('id="sidebar"', page.text)

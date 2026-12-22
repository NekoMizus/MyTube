import json
from unittest.mock import patch

from support import SignedInTest, post, signup
from test_channels import page_data


class RecommendationTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.extras = self.root / "extras"
        context = patch("src.library.EXTRAS", self.extras)
        context.start()
        self.addCleanup(context.stop)
        for n in range(1, 5):
            key = str(n) * 11
            folder = self.root / ("yt" + key)
            folder.mkdir()
            base = folder / folder.name
            base.with_suffix(".webm").touch()
            base.with_suffix(".info.json").write_text(json.dumps({
                "title": "Video " + str(n), "channel": "Pets" if n in (2, 3) else "Music",
                "uploader_id": "@pets" if n in (2, 3) else "@music",
            }))
        related = self.extras / ("1" * 11)
        related.mkdir(parents=True)
        (related / "related.json").write_text(json.dumps([
            {"id": "2" * 11}, {"id": "5" * 11, "title": "Extra", "channel": "Pets", "uploader_id": "@pets"}
        ]))
        post(self.client, "/settings/signups", signup="open", category=1)
        self.viewer = self.app.test_client()
        signup(self.viewer, "viewer", "open")
        self.mine = "/settings/exclusions"
        self.admin = "/settings/algorithm/exclusions"
        self.settings = "/settings/recommendations"

    def ids(self, client, url="/"):
        return [item["id"] for item in page_data(client.get(url))["videos"]]

    def related(self, client):
        return [item["id"] for item in page_data(client.get("/watch?v=11111111111"), "watch")["related"]]

    def test_personal_channel_and_video_do_not_affect_explicit_navigation(self):
        self.assertEqual(self.related(self.client), ["2" * 11, "5" * 11])
        self.assertEqual(self.related(self.viewer), ["2" * 11])
        self.assertEqual(post(self.viewer, self.mine, kind="channel", target="@pEtS").status_code, 302)
        self.assertEqual(self.ids(self.viewer), ["1" * 11, "4" * 11])
        self.assertEqual(self.related(self.viewer), [])
        self.assertIn("2" * 11, self.ids(self.viewer, "/?q=Pets"))
        self.assertEqual(self.viewer.get("/watch?v=22222222222").status_code, 200)
        self.assertIn("2" * 11, self.ids(self.client))
        post(self.viewer, self.mine, kind="video", target="4" * 11)
        self.assertEqual(self.ids(self.viewer), ["1" * 11])
        post(self.viewer, self.mine, action="restore")
        self.assertEqual(len(self.ids(self.viewer)), 4)

    def test_hidden_and_locked_admin_exclusions(self):
        post(self.client, self.admin, scope="category:1", kind="channel", target="@pets", visible="on")
        post(self.client, self.admin, scope="user:2", kind="video", target="4" * 11)
        self.assertEqual(self.ids(self.viewer), ["1" * 11])
        page = self.viewer.get(self.settings)
        self.assertIn("@pets", page.text)
        self.assertIn("Admin rule", page.text)
        self.assertNotIn("4" * 11, page.text)
        self.assertEqual(post(self.viewer, self.mine, action="remove", id=1, scope="category:1").status_code, 404)
        self.assertEqual(post(self.viewer, self.admin, scope="category:1", action="remove", id=1).status_code, 403)
        self.assertEqual(self.viewer.get("/settings/algorithm").status_code, 403)
        self.assertIn("4" * 11, self.client.get("/settings/algorithm?scope=user:2").text)
        self.assertEqual(post(self.client, self.admin, scope="user:1", kind="video", target="1" * 11).status_code, 404)
        post(self.client, self.admin, scope="user:2", action="visibility", id=2)
        self.assertIn("4" * 11, self.viewer.get(self.settings).text)
        post(self.client, self.admin, scope="category:1", action="remove", id=1)
        self.assertIn("2" * 11, self.ids(self.viewer))

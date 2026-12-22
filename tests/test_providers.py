from pathlib import Path
from unittest.mock import patch

from support import SignedInTest, post, signup
from test_channels import page_data, playlist, entry


class ProviderTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.key = "11111111111"
        self.folder = self.root / ("yt" + self.key)
        self.folder.mkdir()
        self.info = {"id": self.key, "title": "YouTube.js", "related": [{"id": "22222222222"}]}
        self.url = f"/watch/{self.key}/metadata"
        self.admin = "/settings/sources"

    @patch("src.download.fetch_image", return_value=("image/jpeg", b"poster"))
    @patch("src.download.youtube_js")
    @patch("src.download.extract")
    def test_primary_and_backup(self, dlp, node, image):
        dlp.side_effect = OSError("unavailable")
        node.return_value = self.info
        self.assertEqual(post(self.client, self.url).status_code, 204)
        node.assert_called_once_with("video", self.key, "metadata")
        self.assertEqual(dlp.call_count, 1)
        (self.folder / (self.folder.name + ".mp4")).touch()
        result = self.app.test_cli_runner().invoke(args=["import-library"])
        self.assertEqual(result.exit_code, 0, result.output)
        data = page_data(self.client.get("/watch"), "watch")
        self.assertEqual(data["video"]["title"], "YouTube.js")
        self.assertEqual(data["related"][0]["id"], "22222222222")
        self.assertEqual(post(self.client, self.admin, provider="youtube-js").status_code, 302)
        self.assertEqual(post(self.client, self.url).status_code, 204)
        self.assertEqual(dlp.call_count, 1)
        node.return_value = {"id": "22222222222", "title": "Wrong video"}

        def fallback(temp, folder, kind):
            stage = Path(temp) / folder.name
            stage.mkdir()
            (stage / (folder.name + ".info.json")).write_text('{"title":"Fallback"}')

        dlp.side_effect = fallback
        self.assertEqual(post(self.client, self.url).status_code, 204)
        self.assertEqual(page_data(self.client.get("/watch"), "watch")["video"]["title"], "Fallback")

    @patch("src.channels.fetch_image", return_value=None)
    @patch("src.channels.youtube_js")
    @patch("src.channels.extract_channel", side_effect=ValueError)
    def test_channel_fallback_and_admin_protection(self, dlp, node, fetch):
        node.return_value = playlist(entry())
        self.assertEqual(post(self.client, "/channels", channel="@example").status_code, 200)
        dlp.assert_called_once()
        node.assert_called_once()
        self.assertIn("yt-dlp metadata fallback", self.client.get("/settings/logs").text)
        self.assertEqual(post(self.client, self.admin, provider="unsupported").status_code, 400)
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.app.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(post(member, self.admin, provider="youtube-js").status_code, 403)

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

    @patch("backend.download.fetch_image", return_value=("image/jpeg", b"poster"))
    @patch("backend.download.youtube_js")
    @patch("backend.download.extract")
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

    @patch("backend.channels.fetch_image", return_value=None)
    @patch("backend.channels.youtube_js")
    @patch("backend.channels.extract_channel", side_effect=ValueError)
    def test_channel_fallback_and_admin_protection(self, dlp, node, fetch):
        node.return_value = playlist(entry())
        self.assertEqual(post(self.client, "/channels", channel="@example").status_code, 200)
        dlp.assert_called_once()
        node.assert_called_once()
        self.assertIn("yt-dlp metadata fallback", self.client.get("/settings/logs").text)
        self.assertEqual(post(self.client, self.admin, provider="unsupported").status_code, 400)
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(post(member, self.admin, provider="youtube-js").status_code, 403)

    def test_yt_dlp_watch_suggestions_from_compact_cards(self):
        from backend.youtube import YoutubeDL, YoutubeTabIE, suggestions

        owner = {"browseId": "UC" + "a" * 22, "canonicalBaseUrl": "/@artist"}
        avatar = {"commandContext": {"onTap": {"innertubeCommand": {"browseEndpoint": owner}}}}
        rows = [
            {"metadataParts": [{"text": {"content": "Artist"}}]},
            {"metadataParts": [{"text": {"content": "97K"}, "accessibilityLabel": "97 thousand views"},
                               {"text": {"content": "1mo ago"}, "accessibilityLabel": "1 month ago"}]}
        ]
        metadata = {"title": {"content": "Some song"},
                    "image": {"decoratedAvatarViewModel": {"rendererContext": avatar}},
                    "metadata": {"contentMetadataViewModel": {"metadataRows": rows}}}
        video = {"contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "contentId": "22222222222",
                 "metadata": {"lockupMetadataViewModel": metadata}}
        cards = [{"lockupViewModel": video}, {"lockupViewModel": {"contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST"}}]
        group = {"results": [{"itemSectionRenderer": {"contents": cards}}]}
        data = {"contents": {"twoColumnWatchNextResults": {"secondaryResults": {"secondaryResults": group}}}}
        with YoutubeDL({"quiet": True}, auto_init=False) as ydl:
            item, = suggestions(data, YoutubeTabIE(ydl))
        self.assertEqual(item["title"], "Some song")
        self.assertEqual(item["channel_id"], owner["browseId"])
        self.assertEqual(item["channel"], "Artist")
        self.assertEqual(item["uploader_id"], "@artist")
        self.assertEqual(item["view_count"], 97000)
        self.assertGreater(item["timestamp"], 0)
        self.assertNotIn("url", item)

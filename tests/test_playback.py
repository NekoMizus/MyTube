import json
from unittest.mock import patch

from support import SignedInTest, post, signup


class PlaybackTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.key = "11111111111"
        folder = self.root / ("yt" + self.key)
        folder.mkdir()
        self.base = folder / folder.name
        self.base.with_suffix(".webm").write_bytes(b"video")
        self.base.with_suffix(".info.json").write_text(json.dumps({"title": "Demo", "duration": 90}))
        self.watch = "/watch?v=" + self.key
        self.stats = f"/watch/{self.key}/stats"
        self.client.get(self.watch)

    def member(self):
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.app.test_client()
        signup(member, "member", "open")
        return member

    @patch("src.playback.subprocess.run")
    def test_stats_probe_only_selected_playback_files(self, run):
        run.return_value.stdout = json.dumps({"streams": [
            {"codec_type": "video", "codec_name": "vp9", "color_space": "bt709", "tags": "private"},
            {"codec_type": "audio", "codec_name": "opus"},
        ]})
        self.assertEqual(self.client.get(self.stats).json,
                         {"video": "vp9", "audio": "opus", "color": "bt709", "size": 5})
        self.assertEqual(run.call_args.args[0][-1], str(self.base.with_suffix(".webm")))
        self.base.with_suffix(".360p.mp4").write_bytes(b"low")
        run.side_effect = OSError("private")
        self.assertEqual(self.client.get(self.stats + "?file=" + self.base.name + ".360p.mp4").json, {"size": 3})

    @patch("src.playback.probe")
    def test_stats_enforce_access_and_reject_private_paths(self, probe):
        for name in ("../file.webm", self.base.name + ".info.json", "channel.jpg", "https://example.org"):
            self.assertEqual(self.client.get(self.stats, query_string={"file": name}).status_code, 404)
        member = self.member()
        post(self.client, "/settings/categories/1", name="Restricted")
        self.assertEqual(member.get(self.stats).status_code, 403)
        probe.assert_not_called()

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
        member = self.web.test_client()
        signup(member, "member", "open")
        return member

    def test_miniplayer_allows_only_same_origin_browsing_views(self):
        def policy(path, embedded=True):
            headers = {"Sec-Fetch-Dest": "iframe"} if embedded else {}
            return self.client.get(path, headers=headers).headers["Content-Security-Policy"]

        for path in ("/", "/settings", "/clips", "/playlist"):
            self.assertIn("frame-ancestors 'self'", policy(path))
            self.assertIn("frame-ancestors 'none'", policy(path, False))
        self.assertIn("frame-ancestors 'self'", policy("/?_mini=1", False))
        self.assertIn("frame-ancestors 'none'", policy(self.watch))
        self.assertIn("frame-ancestors 'none'", policy("/login"))

    @patch("backend.playback.subprocess.run")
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

    @patch("backend.playback.probe")
    def test_stats_enforce_access_and_reject_private_paths(self, probe):
        for name in ("../file.webm", self.base.name + ".info.json", "channel.jpg", "https://example.org"):
            self.assertEqual(self.client.get(self.stats, query_string={"file": name}).status_code, 404)
        member = self.member()
        post(self.client, "/settings/categories/1", name="Restricted")
        self.assertEqual(member.get(self.stats).status_code, 403)
        probe.assert_not_called()

    def test_clip_shares_an_interval_without_copying_media_or_granting_management(self):
        member = self.member()
        fields = dict(video_id=self.key, name="A <great> moment", start_ms=1250, end_ms=3250)
        before = list(self.root.rglob("*"))
        response = post(self.client, "/clips", **fields)
        self.assertEqual(response.status_code, 201)
        link = response.json["url"]
        self.assertEqual(list(self.root.rglob("*")), before)
        self.assertIn("A &lt;great&gt; moment", self.client.get("/clips").text)
        self.assertNotIn("A &lt;great&gt; moment", member.get("/clips").text)
        page = member.get(link)
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="playing-clip"', page.text)
        self.assertIn('"start_ms": 1250', page.text)
        self.assertIn('"end_ms": 3250', page.text)
        self.assertNotIn("A <great>", page.text)
        self.assertEqual(self.web.test_client().get(link).status_code, 302)
        delete = "/clips/" + link.split("clip=")[1] + "/delete"
        self.assertEqual(post(member, delete).status_code, 404)
        self.assertEqual(post(member, "/settings/export").json["clips"], [])
        self.assertEqual(post(self.client, "/settings/export").json["clips"][0]["start_ms"], 1250)
        post(self.client, "/settings/categories/1", name="Restricted")
        self.assertEqual(member.get(link).status_code, 403)
        self.assertEqual(member.get("/clips").status_code, 403)
        self.assertEqual(post(self.client, delete).status_code, 302)
        self.assertEqual(self.client.get(link).status_code, 404)
        self.assertEqual(self.base.with_suffix(".webm").read_bytes(), b"video")

    def test_clips_require_csrf_a_local_source_and_a_valid_range(self):
        fields = dict(video_id=self.key, name="Test clip", start_ms=0, end_ms=750)
        self.assertEqual(self.client.post("/clips", data=fields).status_code, 403)
        for change in [dict(name=" "), dict(name="x"*101), dict(start_ms=-1), dict(start_ms=751),
                       dict(end_ms=0), dict(end_ms="nan"), dict(end_ms=120000)]:
            self.assertEqual(post(self.client, "/clips", **{**fields, **change}).status_code, 400)
        fields["video_id"] = "22222222222"
        self.assertEqual(post(self.client, "/clips", **fields).status_code, 404)
        self.assertEqual(post(self.client, "/settings/export").json["clips"], [])

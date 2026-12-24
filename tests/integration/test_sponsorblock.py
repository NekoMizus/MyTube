import json
from unittest.mock import patch

import requests

from backend.sponsorblock import _lookup
from support import SignedInTest, post, signup


class SponsorBlockTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.key = "11111111111"
        self.url = f"/watch/{self.key}/sponsors"
        for name in ("yt" + self.key, "nvsm9"):
            folder = self.root / name
            folder.mkdir()
            (folder / (name + ".webm")).write_bytes(b"video")
        self.addCleanup(_lookup.cache_clear)
        get = patch("backend.sponsorblock.requests.get")
        self.get = get.start()
        self.addCleanup(get.stop)
        self.response = self.get.return_value.__enter__.return_value
        self.response.status_code = 200
        self.page = self.client.get("/watch?v=" + self.key)

    @patch("backend.sponsorblock.monotonic")
    def test_only_sponsor_skips_for_the_exact_video_are_returned_and_cached(self, clock):
        clock.return_value = 100
        self.assertIn('id="skip-sponsor"', self.page.text)
        self.assertIn(f'data-url="{self.url}"', self.page.text)
        self.get.assert_not_called()
        row = {"category": "sponsor", "actionType": "skip", "segment": [15.5, 22], "UUID": "unused"}
        data = [
            {"videoID": "22222222222", "segments": [row]},
            {"videoID": self.key, "segments": [
                row, dict(row, segment=[0, 5.8], videoDuration=60),
                dict(row, category="intro"), dict(row, actionType="mute"),
                dict(row, segment=[-1, 2]), dict(row, segment=[1, 1]), dict(row, segment=[5, 1]),
                dict(row, segment=[True, 2]), dict(row, segment=[1, "2"]), dict(row, segment=[1]),
                dict(row, videoDuration=float("nan")), None,
            ]},
        ]
        body = json.dumps(data).encode()
        self.response.iter_content.return_value = [body[:100], body[100:]]
        for _ in range(2):
            self.assertEqual(self.client.get(self.url).json, {"segments": [
                {"start": 0, "end": 5.8, "duration": 60}, {"start": 15.5, "end": 22, "duration": 0},
            ]})
        self.get.assert_called_once_with("https://sponsor.ajay.app/api/skipSegments/534a",
                                         params={"category": "sponsor", "actionType": "skip"},
                                         stream=True, timeout=(3, 5), allow_redirects=False)
        clock.return_value += 3600
        self.response.iter_content.return_value = [json.dumps(data[:1]).encode()]
        self.assertEqual(self.client.get(self.url).json, {"segments": []})

    def test_no_remote_lookup_for_nico_missing_media_or_denied_viewers(self):
        self.assertNotIn('id="skip-sponsor"', self.client.get("/watch?nv=sm9").text)
        for key in ("nv:sm9", "invalid", "22222222222"):
            self.assertEqual(self.client.get(f"/watch/{key}/sponsors").status_code, 404)
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        self.assertEqual(member.get(self.url).status_code, 302)
        signup(member, "viewer", "open")
        post(self.client, "/settings/categories/1", name="Members", comments="on")
        self.assertEqual(member.get(self.url).status_code, 403)
        self.get.assert_not_called()

    def test_failure_is_retryable_and_no_segments_is_a_success(self):
        self.get.side_effect = requests.Timeout("private")
        self.assertEqual(self.client.get(self.url).status_code, 502)
        self.get.side_effect = None
        for body in (b"invalid", b"{}", b" " * 524288 + b"[]"):
            self.response.iter_content.return_value = [body]
            self.assertEqual(self.client.get(self.url).status_code, 502)
        self.response.status_code = 404
        self.assertEqual(self.client.get(self.url).json, {"segments": []})

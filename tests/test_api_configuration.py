from unittest.mock import patch

from src.storage import video_folder
from test_api_sessions import SessionTest


class ServerSettingsTest(SessionTest):
    def test_storage_rules_are_atomic_and_only_unused_locations_can_be_removed(self):
        path = "/admin/storage"
        archive = self.root.parent / "archive"
        archive.mkdir()
        data = {"label": "Second drive", "path": str(archive)}
        created = self.send(path, data)
        self.assertEqual(created.status_code, 201)
        key = created.json["id"]
        self.assertEqual(self.get(path).json["locations"], [dict(data, total=0, id=key)])
        self.assertEqual(self.send(path, data).status_code, 400)
        rule = {"purpose": "topic", "topic": "Nature", "id": key}
        self.assertEqual(self.send(path + "/rules", rule, "PUT").status_code, 204)
        self.assertEqual(self.send(f"{path}/{key}", method="DELETE").status_code, 400)
        for invalid in ({"id": True}, {"id": 500}, {"id": 2**64}, {"topic": ""}, {"topic": ["name"]},
                        {"purpose": "yt"}, {"purpose": []}):
            self.assertEqual(self.send(path + "/rules", rule | invalid, "PUT").status_code, 400)
        self.assertEqual(self.get(path).json["rules"], {"topic:nature": key})
        with self.app.app_context():
            self.assertEqual(video_folder("11111111111", topic="NATURE").parent, archive)
        self.assertEqual(self.send(path + "/rules", dict(rule, id=0), "PUT").status_code, 204)
        self.assertEqual(self.send(f"{path}/{key}", method="DELETE").status_code, 204)
        self.assertTrue(archive.is_dir())
        self.assertFalse(self.get(path).json["locations"])

    def test_storage_path_validation(self):
        for path in (str(self.root), "/", str(self.app.static_folder), "relative", "bad\0path", 25):
            self.assertEqual(self.send("/admin/storage", {"label": "Disk", "path": path}).status_code, 400)

    def test_download_limits_are_enforced_for_members_and_categories(self):
        member = self.member()
        self.send("/admin/users/2", {"overrides": {"download": "allow"}}, "PATCH")
        path = "/admin/limits"
        values = {"hourly": None, "daily": None, "weekly": None, "monthly": None}
        for target in ("category", "user"):
            key = 1 if target == "category" else 2
            limits = dict(values, **{target + "_id": key})
            self.assertEqual(self.send(path, dict(limits, daily=0), "PUT").status_code, 204)
            result = self.get(path + "?target=" + target).json
            self.assertEqual(result["items"][0]["daily"], 0)
            self.assertEqual(result["items"][0]["target"], key)
            with patch.object(self.app.extensions["downloads"], "start") as worker:
                response = self.send("/downloads", {"kind": "video", "video_id": "11111111111"}, headers=member)
                self.assertEqual(response.status_code, 429)
                self.assertIn("Retry-After", response.headers)
                worker.assert_not_called()
            self.assertEqual(self.send(path, limits, "PUT").status_code, 204)
            self.assertIsNone(self.get(path + "?target=" + target).json["items"][0]["daily"])

    def test_limits_reject_missing_or_ambiguous_targets_and_invalid_windows(self):
        path = "/admin/limits"
        limits = {"category_id": 1, "hourly": None, "daily": 1, "weekly": 20, "monthly": None}
        for data in ({"user_id": 1}, {"daily": -1}, {"weekly": 10**9 + 1}, {"daily": False},
                     {"hourly": "0"}, {"category_id": None}, {"category_id": {}}, {"user_id": None}):
            self.assertEqual(self.send(path, limits | data, "PUT").status_code, 400)
        self.assertEqual(self.send(path, {"category_id": 1}, "PUT").status_code, 400)
        self.assertEqual(self.send(path, dict(limits, category_id=9999), "PUT").status_code, 404)
        self.assertEqual(self.get(path + "?target=unknown").status_code, 400)
        self.assertIsNone(self.get(path).json["items"][0]["weekly"])

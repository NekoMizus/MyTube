from unittest.mock import patch

from backend.storage import video_folder
from api_support import SessionTest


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
        public = self.root.parent / "client/website/static"
        assets = public / "assets"
        assets.mkdir(parents=True)
        legacy = self.root.parent / "website/static"
        legacy.mkdir(parents=True)
        alias = self.root.parent / "alias"
        alias.symlink_to(assets, target_is_directory=True)
        self.app.root_path = str(self.root.parent)
        for path in (str(self.root), "/", str(public), str(assets), str(legacy), str(alias), "relative", "bad\0path", 25):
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

    def test_provider_and_downloader_inheritance(self):
        providers = self.get("/admin/sources").json
        self.assertEqual(set(providers["datasets"]), {"channels", "videos"})
        self.assertEqual(set(providers["providers"]), {"yt-dlp", "youtube-js"})
        for name in providers["providers"]:
            self.assertEqual(self.send("/admin/sources", {"provider": name}, "PUT").status_code, 204)
            self.assertEqual(self.get("/admin/sources").json["provider"], name)
        self.assertEqual(self.send("/admin/sources", {"provider": "other"}, "PUT").status_code, 400)
        path = "/admin/downloader"
        settings = self.get(path).json["configs"]
        self.assertEqual(settings["watch"]["parent"], "video")
        self.assertIn("mp4", settings["video"]["fields"]["format"]["choices"])
        self.assertIn("retries", settings["video"]["extra"])
        data = {"format": "mp4", "retries": "5"}
        self.assertEqual(self.send(path + "/video", data, "PATCH").status_code, 204)
        self.assertEqual(self.send(path + "/watch", {"retries": "0"}, "PATCH").status_code, 204)
        config = self.get(path).json["configs"]["watch"]
        self.assertEqual(config["inherited"], data)
        self.assertEqual(config["values"], {"retries": "0"})
        self.assertEqual(self.send(path + "/watch", {"retries": None}, "PATCH").status_code, 204)
        self.assertEqual(self.get(path).json["configs"]["watch"]["values"], {})

    def test_downloader_rejects_invalid_fields_and_changes_together(self):
        path = "/admin/downloader"
        self.assertEqual(self.send(path + "/unknown", {"height": "720"}, "PATCH").status_code, 404)
        for data in ({}, {"output": "/elsewhere"}, {"format": "mp4", "retries": "999"},
                     {"format": "--exec"}, {"height": ""}, {"retries": False}, {"retries": ["2"]}):
            self.assertEqual(self.send(path + "/video", data, "PATCH").status_code, 400)
        self.assertEqual(self.get(path).json["configs"]["video"]["values"], {})

    def test_import_confirmation_and_admin_only_job_visibility(self):
        path = "/admin/youniverse"
        bulk = self.app.extensions["bulk"]
        viewer = self.member()
        self.send("/admin/users/2", {"overrides": {"download": "allow"}}, "PATCH")
        app = self.token(["downloads:write"])
        command = {"dataset": "channels", "limit": 0}
        with patch.object(bulk, "start") as start, patch.object(self.app.extensions["downloads"], "start") as normal:
            for invalid in ({}, {"limit": True}, {"limit": 100000001}, {"entire": 1},
                            {"entire": "yes"}, {"dataset": "other"}, {"dataset": []}):
                self.assertEqual(self.send(path, command | invalid).status_code, 400)
            start.assert_not_called()
            request = self.send(path, dict(command, entire=True))
            self.assertEqual(request.status_code, 202)
            self.assertEqual(request.location, request.json["url"])
            self.assertEqual(self.send(path, dict(command, entire=True)).location, request.location)
            self.assertEqual(self.get("/jobs").json["items"][0]["kind"], "youniverse")
            pending = self.remote.get(request.location, headers=self.owner)
            self.assertEqual(pending.json["limit"], 0)
            self.assertEqual(pending.json["dataset"], "channels")
            self.assertIn("Retry-After", pending.headers)
            self.assertEqual(start.call_count, 3)
            normal.assert_not_called()
            for denied in (viewer, app):
                self.assertEqual(self.get("/jobs", denied).json["items"], [])
                self.assertEqual(self.remote.get(request.location, headers=denied).status_code, 404)
        result = {"processed": 12, "inserted": 11, "invalid": 1}
        with patch.dict(bulk.handlers, youniverse=lambda **params: result):
            bulk.drain()
        job = self.remote.get(request.location, headers=self.owner)
        self.assertEqual(job.json["state"], "done")
        self.assertEqual(job.json["result"], result)
        self.assertEqual(self.get("/queue").json["items"][0]["target"], "channels")

from backend.accounts import database
from test_api_sessions import SessionTest

MINE = "/me/recommendations"
ADMIN = "/admin/recommendations"
VIDEO = "11111111111"


class RecommendationApiTest(SessionTest):
    def setUp(self):
        super().setUp()
        self.headers = self.member()
        folder = self.root / ("yt" + VIDEO)
        folder.mkdir()
        (folder / (folder.name + ".webm")).write_bytes(b"video")
        self.get("/home")

    def update(self, data):
        return self.send(MINE, data, "PATCH")

    def policy(self, rules, scope="all"):
        return self.send(ADMIN + "?scope=" + scope, {"rules": rules}, "PATCH", self.owner)

    def test_partial_settings_roll_back_as_a_unit(self):
        settings = {"display": {"advanced": True, "hover_previews": False, "preview_delay_ms": 350},
                    "rules": {"page_size": {"value": 43}, "tag_penalty": {"value": 0.18}}}
        self.assertEqual(self.update(settings).status_code, 204)
        self.assertEqual(self.update({"rules": {"block_shorts": {"value": 0, "mode": "latest"}}}).status_code, 204)
        current = self.get(MINE).json
        self.assertTrue(current["display"]["advanced"])
        self.assertFalse(current["display"]["hover_previews"])
        self.assertTrue(current["display"]["resume_previews"])
        self.assertEqual(current["rules"]["tag_penalty"]["value"], 0.18)
        self.assertEqual(current["rules"]["block_shorts"]["mode"], "latest")
        self.assertNotIn("block_shorts", self.get("/home").json["settings"]["blocks"])
        for bad in ({"page_size": {"value": 2.3}}, {"likes": {"value": True}}, {"likes": {"mode": "latest"}},
                    {"block_music": {"mode": []}}, {"tag_penalty": {"value": 0.001}}, {"unknown": {"value": 1}}):
            result = self.update({"rules": {"channel": {"value": 1}, **bad}})
            self.assertEqual(result.status_code, 400, bad)
        for bad in ({"score_detail": "bad"}, {"availability": []}, {"preview_delay_ms": 1}, {"advanced": 1}):
            self.assertEqual(self.update({"display": bad, "rules": {"page_size": {"value": 10}}}).status_code, 400)
        self.assertEqual(self.get(MINE).json, current)

    def test_admin_limits_and_telemetry_revisions(self):
        self.assertEqual(self.get(ADMIN).status_code, 403)
        self.assertEqual(self.send(ADMIN, {"rules": {}}, "PATCH").status_code, 403)
        self.assertEqual(self.policy({"completion": {"policy": "allow"},
                                      "page_size": {"policy": "allow", "maximum": 10}}, "category:1").status_code, 204)
        policy = self.get(ADMIN + "?scope=category:1", self.owner).json
        self.assertEqual(policy["scope"], "category:1")
        self.assertEqual(policy["rules"]["page_size"]["override"]["maximum"], 10)
        self.assertIn("category:1", policy["scopes"])
        self.assertEqual(self.get(MINE).json["rules"]["page_size"]["value"], 10)
        payload = {"video": VIDEO, "sample": "a" * 32, "signals": {"completion": {"revision": "", "value": 70}}}
        self.assertEqual(self.send("/telemetry", payload).status_code, 403)
        self.assertEqual(self.update({"rules": {"completion": {"mode": "use"}}}).status_code, 400)
        choice = {"rules": {"completion": {"mode": "record", "revision": ""}}}
        self.assertEqual(self.update(choice).status_code, 204)
        self.assertEqual(self.update(choice).status_code, 400)
        revision = self.get("/home").json["settings"]["tracking"]["completion"]
        payload["signals"]["completion"]["revision"] = revision
        self.assertEqual(self.send("/telemetry", payload).status_code, 204)
        self.assertEqual(self.get(MINE).json["rules"]["completion"]["samples"], 1)
        exported = self.get("/me/export").json["recommendations"]
        self.assertEqual(exported["samples"][0]["value"], 70)
        self.assertEqual(exported["consent"]["completion"], "record")
        self.assertNotIn(revision, str(exported))
        self.assertEqual(self.send("/telemetry/completion", method="DELETE").status_code, 204)
        self.assertEqual(self.send("/telemetry", payload).status_code, 403)
        self.assertEqual(self.get(MINE).json["rules"]["completion"]["samples"], 0)
        self.assertEqual(self.policy({"completion": {"policy": "deny"}}, "user:2").status_code, 204)
        self.assertEqual(self.get(MINE).json["rules"]["completion"]["mode"], "pending")
        self.assertNotIn("completion", self.get("/home").json["settings"]["tracking"])

    def test_managed_exclusions_remain_private_and_locked(self):
        path = "/exclusions?scope=category:1"
        video = {"kind": "video", "target": VIDEO, "visible": False}
        self.assertEqual(self.send(path, video).status_code, 403)
        self.assertEqual(self.send(path, video, headers=self.owner).status_code, 204)
        self.assertEqual(self.get("/home").json["videos"], [])
        self.assertEqual(self.get("/exclusions").json["items"], [])
        entry = self.get(path, self.owner).json["items"][0]["id"]
        self.assertEqual(self.send(f"/exclusions/{entry}/visibility?scope=category:1", headers=self.owner).status_code, 204)
        self.assertTrue(self.get("/exclusions").json["items"][0]["locked"])
        self.assertEqual(self.send(f"/exclusions/{entry}", method="DELETE").status_code, 404)
        self.assertEqual(self.send("/exclusions/import", {"videos": ["nv:sm9", "bad"]}).status_code, 400)
        self.assertEqual(len(self.get("/exclusions").json["items"]), 1)
        self.assertEqual(self.send("/exclusions/import", {"videos": ["nv:sm9", "nv:sm9"]}).status_code, 204)
        self.assertEqual(len(self.get("/exclusions").json["items"]), 2)
        self.assertEqual(self.send(path, method="DELETE").status_code, 403)
        self.assertEqual(self.send("/exclusions", method="DELETE").status_code, 204)
        self.assertEqual(self.send("/exclusions", {"kind": "channel", "target": "@test"}).status_code, 204)
        self.assertEqual(len(self.get("/exclusions").json["items"]), 2)
        self.assertEqual(self.send("/exclusions", method="DELETE").status_code, 204)
        self.assertEqual(len(self.get("/exclusions").json["items"]), 1)
        self.assertEqual(self.send(f"/exclusions/{entry}?scope=category:1", method="DELETE",
                                   headers=self.owner).status_code, 204)
        self.assertEqual(self.get("/home").json["videos"][0]["id"], VIDEO)

    def test_app_tokens_and_malformed_nested_input(self):
        app = self.token()
        for path in (MINE, ADMIN, "/exclusions"):
            self.assertEqual(self.get(path, app).status_code, 403)
        self.assertEqual(self.send("/telemetry", {}, headers=app).status_code, 403)
        self.assertEqual(self.send("/exclusions/import", {"videos": ["\ud800"]}).status_code, 400)
        self.assertEqual(self.update({"rules": {"likes": {"value": float("nan")}}}).status_code, 400)
        with self.app.app_context():
            self.assertEqual(database().execute("SELECT count(*) FROM signal_samples").fetchone()[0], 0)

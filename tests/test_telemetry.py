import json
from unittest.mock import patch
from uuid import uuid4

from backend.accounts import database
from backend.rules import TELEMETRY
from backend.telemetry import opinion
from support import SignedInTest, csrf, post, signup
from test_channels import page_data


class TelemetryTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.video = "1" * 11
        for n in range(1, 5):
            key = str(n) * 11
            folder = self.root / ("yt" + key)
            folder.mkdir()
            base = folder / folder.name
            base.with_suffix(".webm").touch()
            name = "Piano" if n % 2 else "Cooking"
            base.with_suffix(".info.json").write_text(json.dumps({
                "title": name + " lessons", "channel": name, "tags": [name],
                "comments": [{"id": "c", "text": "Love it" if n % 2 else "Terrible!"}]
            }))
        post(self.client, "/settings/signups", signup="open", category=1)
        self.viewer = self.web.test_client()
        signup(self.viewer, "viewer", "open")
        self.token = csrf(self.viewer)
        self.policy = "/settings/algorithm"
        self.preferences = "/settings/recommendations"
        self.clear = "/settings/telemetry/clear"
        self.initial = self.config()

    def config(self, client=None):
        return page_data((client or self.viewer).get("/"), "recommendation")

    def enable(self, *rules, scope="all"):
        post(self.client, self.policy + "?scope=" + scope, **{"enabled_" + key: "allow" for key in rules})
        post(self.viewer, self.preferences, **{"mode_" + key: "use" for key in rules})
        self.grants = self.config()["tracking"]
        self.assertEqual(set(self.grants), set(rules))

    def send(self, video=None, sample=None, playlist=None, **fields):
        payload = {"video": video or self.video, "sample": sample or str(uuid4()), "playlist": playlist,
                   "signals": {key: {"revision": self.grants.get(key, "forged"), "value": value}
                               for key, value in fields.items()}}
        return self.viewer.post("/settings/telemetry", json=payload, headers={"X-CSRF-Token": self.token}).status_code

    def rows(self):
        with self.app.app_context():
            return [dict(row) for row in database().execute("SELECT * FROM signal_samples ORDER BY id")]

    def test_mutual_consent_scope_and_revocation(self):
        self.assertEqual(self.initial["tracking"], {})
        self.assertFalse(any(self.initial["weights"][key] for key in TELEMETRY))
        post(self.viewer, self.preferences, mode_completion="use")
        self.grants = self.config()["tracking"]
        self.assertEqual(self.grants, {})
        self.assertEqual(self.send(completion=90), 403)
        post(self.client, self.policy + "?scope=category:1", enabled_completion="allow")
        self.assertEqual(self.config()["tracking"], {})
        self.enable("completion", scope="category:1")
        self.assertEqual(self.config(self.client)["tracking"], {})
        self.assertEqual(self.send(completion=90), 204)
        post(self.client, self.policy + "?scope=user:2", enabled_completion="deny")
        self.assertEqual(self.send(completion=100), 403)
        self.assertEqual(self.config()["tracking"], {})
        self.assertIn("Choose what to keep", self.viewer.get("/").text)
        post(self.client, self.policy + "?scope=user:2", enabled_completion="inherit")
        self.assertTrue(self.config()["pending"])
        self.assertIn("Recording paused", self.viewer.get(self.preferences).text)
        self.assertEqual(self.send(completion=80), 403)
        post(self.viewer, self.preferences, mode_completion="erase")
        self.assertEqual(self.rows(), [])
        self.assertFalse(self.config()["pending"])

    def test_no_comment_tracking_after_permission_loss(self):
        self.enable("sentiment", "audience", "time")
        self.assertEqual(self.send(sentiment=100), 204)
        post(self.client, "/settings/users/2", category="1", watch="inherit", download="inherit", comments="deny")
        self.assertEqual(self.send(sentiment=-100), 403)
        self.assertEqual(self.send(audience=25), 403)
        self.assertEqual(self.send(time=0), 204)
        self.assertEqual(set(self.config()["tracking"]), {"time"})
        self.assertEqual(self.config()["weights"]["sentiment"], 0)
        self.assertNotIn("lexicon", page_data(self.viewer.get("/watch"), "recommendation"))
        self.assertEqual(len(self.rows()), 2)

    def test_clear_one_or_all_and_block_old_tabs(self):
        self.enable("time", "resumes")
        self.assertEqual(self.send(time=3, resumes=1), 204)
        self.assertEqual(len(self.rows()), 2)
        post(self.client, self.clear, rule="all")
        self.assertEqual(len(self.rows()), 2)
        post(self.viewer, self.clear, rule="time")
        self.assertEqual([row["rule"] for row in self.rows()], ["resumes"])
        self.assertEqual(self.send(time=0), 403)
        self.assertEqual(self.send(resumes=1), 204)
        post(self.viewer, self.clear, rule="all")
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.send(resumes=1), 403)
        self.grants = self.config()["tracking"]
        self.assertEqual(self.send(time=3, resumes=1), 204)
        self.assertEqual(post(self.viewer, self.clear, rule="bad").status_code, 400)

    def test_turn_off_requires_retention_decision(self):
        self.enable("completion")
        self.assertEqual(self.send(completion=30), 204)
        post(self.viewer, self.preferences, completion=0)
        self.assertIn("choose whether to erase", self.viewer.get(self.preferences).text)
        self.assertEqual(self.config()["tracking"], self.grants)
        post(self.viewer, self.preferences, mode_completion="keep")
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.send(completion=20), 403)
        self.assertEqual(self.config()["weights"]["completion"], 0)
        post(self.viewer, self.preferences, mode_completion="record", completion=0)
        self.grants = self.config()["tracking"]
        self.assertEqual(self.send(completion=95), 204)
        self.assertEqual(self.config()["weights"]["completion"], 0)
        self.assertNotIn("signals", page_data(self.viewer.get("/"))["videos"][0])
        post(self.viewer, self.preferences, mode_completion="use", completion=8)
        self.assertEqual(self.config()["weights"]["completion"], 8)
        self.assertEqual(len(self.rows()), 2)
        post(self.viewer, self.preferences, mode_completion="erase")
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.send(completion=0), 403)

    @patch("backend.telemetry.LIMIT", 3)
    def test_samples_are_bounded_validated_and_not_in_activity_logs(self):
        self.enable("completion", "sentiment", "time")
        sample = str(uuid4())
        self.assertEqual(self.send(sample=sample, completion=85), 204)
        self.assertEqual(self.send(sample=sample, completion=60), 204)
        self.assertEqual(self.rows()[0]["value"], 85)
        self.assertEqual(self.send(sentiment="private comment"), 400)
        self.assertEqual(self.send(video="9" * 11, completion=50), 404)
        self.assertEqual(self.send(completion=30, time=6), 400)
        self.assertEqual(self.send(completion=30, resumes=1), 403)
        self.assertEqual(self.send(completion=101), 400)
        self.assertEqual(len(self.rows()), 1)
        for value in range(4):
            self.assertEqual(self.send(completion=value), 204)
        self.assertEqual([row["value"] for row in self.rows()], [1, 2, 3])
        self.assertEqual(self.send(sample=sample, sentiment=100), 204)
        self.assertEqual(self.send(sample=sample, sentiment=-100), 204)
        self.assertEqual(self.rows()[-1]["value"], -100)
        self.assertEqual(self.send(sample=sample, sentiment=None), 204)
        self.assertEqual(len(self.rows()), 3)
        with self.app.app_context():
            self.assertFalse(database().execute("SELECT 1 FROM events WHERE action LIKE '%signals%'").fetchone())

    def test_watch_keeps_consent_but_does_not_score_with_personal_signals(self):
        self.enable("resumes")
        self.assertEqual(self.send(video="3" * 11, resumes=1), 204)
        self.assertIn("resumes", page_data(self.viewer.get("/"))["videos"][2]["signals"])
        page = self.viewer.get("/watch?v=" + self.video)
        settings = page_data(page, "recommendation")
        self.assertEqual(settings["tracking"], self.grants)
        for key in ("history", "likes", "subscribed", "partial", "unwatched", "resumes"):
            self.assertNotIn(key, settings["weights"])
            self.assertNotIn(key, settings["rule_labels"])
        data = page_data(page, "watch")
        self.assertIn("3" * 11, [item["id"] for item in data["related"]])
        for item in [data["video"], *data["related"]]:
            self.assertNotIn("signals", item)

    def test_each_rule_scores_and_only_uses_its_own_samples(self):
        self.enable(*TELEMETRY)
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO playlists (id, source, title) VALUES ('ytPL', 'yt', 'List')")
            for key in (self.video, "3" * 11):
                db.execute("INSERT INTO playlist_items (playlist_id, video_id, position) VALUES ('ytPL', ?, 1)", (key,))
        self.assertEqual(self.send(playlist="other", playlist_frequency=1), 400)
        self.assertEqual(self.send(video="2" * 11, completion=10, emerging=80, fatigue=80, audience=10), 204)
        self.assertEqual(self.send(playlist="ytPL", completion=100, emerging=95, fatigue=95, audience=100,
                                   sentiment=100, resumes=1, playlist_frequency=1, conversion=1,
                                   time=3, season=2, weekday=0), 204)
        a, b, c, d = [item["signals"] for item in page_data(self.viewer.get("/"))["videos"]]
        self.assertGreater(a["resumes"], 0)
        self.assertNotIn("resumes", c)
        for rule in ("completion", "emerging", "audience", "sentiment", "conversion", "playlist_frequency"):
            self.assertGreater(c[rule], 0, rule)
        self.assertLess(b["audience"], 0)
        self.assertLess(d["fatigue"], 0)
        self.assertEqual(c["time"], [0, 0, 0, 1, 0, 0])
        self.assertEqual(c["weekday"], [1, 0, 0, 0, 0, 0, 0])
        self.assertEqual(c["season"], [0, 0, 1, 0])
        self.assertNotIn("signals", page_data(self.client.get("/"))["videos"][0])
        post(self.viewer, self.clear, rule="completion")
        scores = page_data(self.viewer.get("/"))["videos"][2]["signals"]
        self.assertNotIn("completion", scores)
        self.assertIn("emerging", scores)
        self.assertLess(opinion("not great"), 0)
        self.assertGreater(opinion("love this! 😊"), 0)

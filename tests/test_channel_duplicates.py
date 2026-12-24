from urllib.parse import parse_qs, urlsplit

from backend.app import create_api_app
from backend.accounts import database, transaction
from backend.channels import save_uploads
from support import SignedInTest, login, post, signup, website_for
from test_channels import CHANNEL, page_data


NICO = "nv:42"
THIRD = "UC" + "c" * 22
QUEUE = "/settings/duplicates"
REVIEW = QUEUE + "/channels/"
REPORT = "/duplicates/channels"


class ChannelDuplicatesTest(SignedInTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context(), transaction() as db:
            db.executemany("""
                INSERT INTO channels (id, name, handle, metadata_updated, videos_updated)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """, [(CHANNEL, "Studio", "@studio"), (NICO, "Studio Nico", "42"), (THIRD, "Extra", "@extra")])
            db.executemany("""
                INSERT INTO videos (id, title, channel_id, original, list_position) VALUES (?, ?, ?, ?, 0)
            """, [("11111111111", "First", CHANNEL, "one.webm"), ("nv:sm2", "Second", NICO, "two.webm"),
                  ("33333333333", "Third", THIRD, None)])
        post(self.client, "/settings/signups", signup="open", category=1)
        self.member = self.web.test_client()
        signup(self.member, "viewer", "open")

    def report(self, first=CHANNEL, second=NICO, client=None):
        return post(client or self.member, REPORT, channel_id=first, other_id=second)

    def review(self, mode, keep=CHANNEL, report=1):
        return post(self.client, REVIEW + str(report), decision=mode, keep=keep)

    def test_report_permissions_validation_dismissal_and_video_queue_isolation(self):
        self.assertEqual(self.member.post(REPORT).status_code, 403)
        for key in ("", "unknown", CHANNEL, THIRD):
            self.assertEqual(self.report(second=key).status_code, 400)
        self.assertTrue(self.report().json["reported"])
        self.assertFalse(self.report(NICO, CHANNEL).json["reported"])
        self.assertTrue(post(self.member, "/duplicates", video_id="11111111111", other_id="nv:sm2").json["reported"])
        html = self.client.get(QUEUE).text
        for text in ("Studio Nico", "Reported by viewer", "Combine directly", "Combine with tabs", "Merge videos"):
            self.assertIn(text, html)
        self.assertEqual(post(self.member, REVIEW + "1", decision="combined", keep=CHANNEL).status_code, 403)
        self.assertEqual(self.review("combined", THIRD).status_code, 400)
        self.assertEqual(self.review("merge").status_code, 400)
        self.review("dismiss")
        self.review("tabs")
        self.assertNotIn("Combine directly", self.client.get(QUEUE).text)
        self.assertIn("Merge videos", self.client.get(QUEUE).text)
        self.assertFalse(self.report().json["reported"])
        self.assertEqual(len(page_data(self.member.get("/"))["channels"]), 2)
        with self.app.app_context(), transaction() as db:
            db.execute("UPDATE users SET watch = 0 WHERE id = 2")
        self.assertEqual(self.report().status_code, 403)

    def test_combined_preserves_origin_and_provider_refresh(self):
        self.report()
        self.review("combined", NICO)
        for key in (CHANNEL, "@studio"):
            response = self.member.get("/?channel=" + key + "&topic=Music", follow_redirects=True)
            self.assertEqual(len(response.history), 1)
            self.assertEqual(parse_qs(urlsplit(response.history[0].location).query), {"channel": [NICO], "topic": ["Music"]})
            data = page_data(response)
            profile, = data["channels"]
            self.assertEqual(profile["layout"], "combined")
            self.assertEqual([s["channel_id"] for s in profile["sources"]], [NICO, CHANNEL])
            self.assertEqual({v["channel_id"] for v in data["videos"]}, {CHANNEL, NICO})
        self.assertEqual(self.report().status_code, 400)
        with self.app.app_context(), transaction() as db:
            save_uploads(db, CHANNEL, {"44444444444": {"title": "Latest"}})
        data = page_data(self.client.get("/?channel=" + NICO))
        self.assertEqual(next(v for v in data["videos"] if v["title"] == "Latest")["channel_id"], CHANNEL)
        self.assertNotIn("Latest", [v["title"] for v in page_data(self.member.get("/?channel=" + NICO))["videos"]])
        self.assertEqual(page_data(self.member.get("/watch?v=11111111111"), "watch")["video"]["channel"], "Studio")

    def test_tabs_flatten_prior_groups_and_preserve_source_on_old_links(self):
        self.report()
        self.report(NICO, THIRD, self.client)
        self.review("combined")
        self.review("tabs", THIRD, 2)  # The old report no longer refers to the original pair.
        self.assertIn("Report #3", self.client.get(QUEUE).text)
        self.review("tabs", THIRD, 3)
        self.app = create_api_app(self.app.config.copy())
        self.web = website_for(self.app)
        self.member = self.web.test_client()
        self.assertEqual(login(self.member, "viewer").status_code, 302)
        old_tab = self.member.get("/?channel=" + CHANNEL + "&source=" + NICO)
        self.assertEqual(parse_qs(urlsplit(old_tab.location).query), {"channel": [THIRD], "source": [NICO]})
        with self.app.app_context():
            self.assertEqual(database().execute("PRAGMA foreign_key_check").fetchall(), [])
        for key in (NICO, CHANNEL):
            response = self.member.get("/?channel=" + key, follow_redirects=True)
            self.assertEqual(len(response.history), 1)
            self.assertEqual(parse_qs(urlsplit(response.history[0].location).query), {"channel": [THIRD], "source": [key]})
            data = page_data(response)
            profile, = data["channels"]
            self.assertEqual(profile["layout"], "tabs")
            self.assertEqual({s["channel_id"] for s in profile["sources"]}, {THIRD, CHANNEL, NICO})
            self.assertEqual({v["title"] for v in data["videos"]}, {"First", "Second"})

    def test_bell_uses_one_page_and_independent_upload_histories(self):
        def bell(key, enabled):
            return post(self.member, "/channels/" + key + "/notifications", enabled=enabled).json

        self.assertEqual(bell(NICO, 1)["channels"], [NICO])
        self.report()
        self.review("tabs")
        self.assertEqual(self.member.get("/notifications").json["channels"], [CHANNEL])
        self.assertEqual(bell(CHANNEL, 0)["channels"], [])
        self.assertEqual(bell(CHANNEL, 1)["channels"], [CHANNEL])
        with self.app.app_context(), transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM channel_bells").fetchone()[0], 2)
            save_uploads(db, NICO, {"nv:sm4": {"title": "New"}})
            db.execute("UPDATE videos SET original = 'new.webm' WHERE id = 'nv:sm4'")
        self.assertEqual(self.member.get("/notifications").json["unread"], 1)
        self.assertEqual(bell(NICO, 0)["channels"], [])

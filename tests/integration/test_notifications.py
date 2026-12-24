import sqlite3
from unittest.mock import patch

from backend.app import create_api_app
from backend.notifications import queue_channel_checks
from support import SignedInTest, post, signup
from test_channels import CHANNEL, UPDATE, entry, playlist


class NotificationTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)
        self.extract = self.enter_patch("backend.channels.extract_channel", return_value=playlist(entry()))
        self.enter_patch("backend.channels.fetch_image", return_value=None)
        self.assertEqual(post(self.client, "/channels", channel=CHANNEL).status_code, 200)

    def enter_patch(self, *args, **kwargs):
        mock = patch(*args, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def bell(self, enabled, client=None):
        return post(client or self.client, UPDATE + "/notifications", enabled=enabled)

    def refresh(self, *entries):
        self.extract.return_value = playlist(*entries)
        self.assertEqual(post(self.client, UPDATE + "/videos").status_code, 200)

    def test_only_new_uploads_are_unread_and_opening_marks_them_read(self):
        self.assertEqual(self.bell("1").json["channels"], [CHANNEL])
        self.refresh(entry("22222222222", "New"), entry())
        self.refresh(entry(), entry("22222222222", "Edited"))
        self.assertEqual(self.bell("1").json["unread"], 1)
        inbox = post(self.client, "/notifications/read").json
        video, = inbox["videos"]
        self.assertEqual(video["id"], "22222222222")
        self.assertFalse(video["local"])
        self.assertEqual(video["title"], "Edited")
        self.assertEqual(video["channel"], "Example")
        self.assertEqual(video["url"], "/watch?v=22222222222")
        self.assertTrue(video["unread"])
        self.assertEqual(self.client.get("/notifications").json["unread"], 0)
        self.refresh()
        self.assertEqual(post(self.client, "/notifications/read").json["videos"], [])
        self.refresh(entry(), entry("22222222222"))
        self.assertFalse(post(self.client, "/notifications/read").json["videos"][0]["unread"])
        self.assertEqual(self.bell("0").json["channels"], [])
        self.refresh(entry("33333333333"))
        self.assertEqual(post(self.client, "/notifications/read").json["videos"], [])
        self.assertEqual(self.bell("1").json["unread"], 0)

    def test_auth_csrf_validation_and_visibility(self):
        url = UPDATE + "/notifications"
        self.assertEqual(self.client.post(url, data={"enabled": "1"}).status_code, 403)
        self.assertEqual(self.bell("yes").status_code, 400)
        self.assertEqual(post(self.client, "/channels/missing/notifications", enabled="1").status_code, 404)
        post(self.client, "/settings/signups", signup="open", category=1)
        viewer = self.web.test_client()
        signup(viewer, "viewer", "open")
        self.assertEqual(self.bell("1", viewer).status_code, 404)
        self.bell("1")
        self.refresh(entry("22222222222"))
        self.assertEqual(viewer.get("/notifications").json["channels"], [])
        self.assertEqual(post(viewer, "/notifications/read").json["videos"], [])
        self.assertEqual(self.client.get("/notifications").json["unread"], 1)
        post(self.client, "/settings/users/2", category=1, watch="deny", download="allow", comments="deny")
        self.assertEqual(viewer.get("/notifications").status_code, 403)
        self.assertEqual(self.bell("1", viewer).status_code, 403)

    def advance_day(self):
        with self.db:
            self.db.execute("UPDATE channels SET videos_updated = datetime(videos_updated, '-1 day')")
            self.db.execute("UPDATE jobs SET created = datetime(created, '-1 day')")

    def check(self):
        # Exercise the real worker synchronously, without sleeping for the scheduler.
        queue = self.app.extensions["downloads"]
        with self.app.app_context(), patch.object(queue, "start", side_effect=queue.drain):
            queue_channel_checks()

    def member(self):
        post(self.client, "/settings/signups", signup="open", category=1)
        post(self.client, "/settings/categories/1", name="Members", watch="on", download="on")
        client = self.web.test_client()
        signup(client, "member", "open")
        return client

    def test_daily_shared_check_survives_restart_and_stops_after_last_opt_out(self):
        member = self.member()
        self.bell("1")
        self.bell("1", member)
        self.extract.reset_mock()
        self.check()
        self.extract.assert_not_called()
        self.advance_day()
        self.app = create_api_app(self.app.config.copy())
        self.extract.return_value = playlist(entry("22222222222"), entry())
        self.check()
        self.check()
        self.extract.assert_called_once_with("https://www.youtube.com/channel/" + CHANNEL, videos=True)
        self.assertEqual(self.client.get("/notifications").json["unread"], 1)
        self.assertEqual(member.get("/notifications").json["unread"], 1)
        post(self.client, "/notifications/read")
        self.assertEqual(member.get("/notifications").json["unread"], 1)
        self.bell("0")
        self.advance_day()
        self.extract.return_value = playlist(entry("33333333333"), entry("22222222222"), entry())
        self.check()
        self.assertEqual(member.get("/notifications").json["unread"], 2)
        self.assertEqual(self.client.get("/notifications").json["unread"], 0)
        self.bell("0", member)
        self.advance_day()
        self.check()
        self.assertEqual(self.extract.call_count, 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM upload_events").fetchone()[0], 0)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_first_check_sets_baseline_and_failure_keeps_last_list(self):
        with self.db:
            self.db.execute("UPDATE channels SET videos_updated = NULL")
        self.bell("1")
        self.assertTrue(self.app.extensions["channel_checks"].is_set())
        self.extract.return_value = playlist(entry(), entry("22222222222"))
        self.check()
        self.assertEqual(post(self.client, "/notifications/read").json["videos"], [])
        self.advance_day()
        self.extract.reset_mock()
        self.extract.side_effect = OSError()
        self.check()
        self.check()
        self.extract.assert_called_once()
        self.assertEqual(self.db.execute("SELECT count(*) FROM videos").fetchone()[0], 2)
        self.advance_day()
        self.extract.side_effect = None
        self.extract.return_value = playlist(entry("33333333333"), entry())
        self.check()
        self.assertEqual(self.client.get("/notifications").json["unread"], 1)

    def test_shorts_import_preserves_pending_baseline_and_reports_new_shorts_once(self):
        with self.db:
            self.db.execute("UPDATE channels SET videos_updated = NULL")
        self.bell("1")
        short = entry("22222222222")
        self.extract.return_value = playlist(short)
        self.assertEqual(post(self.client, UPDATE + "/shorts").status_code, 200)
        self.assertIsNone(self.db.execute("SELECT since FROM channel_bells").fetchone()[0])
        self.refresh(entry(), short, entry("33333333333"))
        self.assertEqual(self.client.get("/notifications").json["unread"], 0)
        self.extract.return_value = playlist(entry("44444444444"), short)
        for _ in range(2):
            self.assertEqual(post(self.client, UPDATE + "/shorts").status_code, 200)
        self.assertEqual(self.client.get("/notifications").json["unread"], 1)

    def test_limits_and_permission_changes_apply_to_scheduled_requests_and_inbox(self):
        member = self.member()
        self.bell("1", member)
        self.advance_day()
        self.extract.reset_mock()
        post(self.client, "/settings/limits", user_id=2, daily=0)
        self.check()
        self.extract.assert_not_called()
        post(self.client, "/settings/limits", user_id=2, daily=1)
        post(self.client, "/settings/users/2", category=1, watch="allow", download="deny", comments="deny")
        self.check()
        self.extract.assert_not_called()
        self.refresh(entry("22222222222"), entry())
        self.assertEqual(member.get("/notifications").json["unread"], 0)
        self.assertEqual(post(member, "/notifications/read").json["videos"], [])
        with self.db:
            self.db.execute("UPDATE videos SET original = 'local.webm' WHERE id = '22222222222'")
        self.assertEqual(member.get("/notifications").json["unread"], 1)
        post(self.client, "/settings/users/2", category=1, watch="allow", download="allow", comments="deny")
        self.advance_day()
        self.check()
        self.assertEqual(self.db.execute("SELECT user_id, category_id FROM jobs ORDER BY id DESC LIMIT 1").fetchone(),
                         (2, 1))

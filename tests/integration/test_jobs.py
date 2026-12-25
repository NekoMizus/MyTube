from contextlib import closing
from threading import Event
import sqlite3
import time
from unittest.mock import patch

from backend.app import create_api_app
from support import SignedInTest, csrf, post, signup, website_for


class QueueTest(SignedInTest):
    def setUp(self):
        super().setUp()
        post(self.client, "/settings/signups", signup="open", category=1)
        post(self.client, "/settings/categories/1", name="Members", watch="on", download="on")
        self.viewer = self.web.test_client()
        signup(self.viewer, "alice", "open")
        self.other = self.web.test_client()
        signup(self.other, "bob", "open")
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)

    def request(self, client, key=1, background=False):
        headers = {"X-CSRF-Token": csrf(client), "X-MyTube": "watch"}
        if background:
            headers["Prefer"] = "respond-async"
        return client.post(f"/watch/download/{key:011}", headers=headers)

    def finish(self, location, client=None):
        for _ in range(150):
            response = (client or self.viewer).get(location)
            if response.status_code != 202 and not self.app.extensions["downloads"].busy:
                return response
            time.sleep(0.02)
        self.fail("Download did not complete")

    def test_async_request_shared_work_and_permission_recheck(self):
        started, release = Event(), Event()

        def download(folder):
            started.set()
            self.assertTrue(release.wait(5))
            folder.mkdir()
            (folder / (folder.name + ".mp4")).touch()

        with patch("backend.app.download", side_effect=download) as mock:
            result = self.request(self.viewer, background=True)
            self.assertEqual(result.status_code, 202)
            self.assertTrue(started.wait(2))
            try:
                summary = "/jobs/availability"
                self.assertEqual(self.other.get(summary).json, {"user": 3, "videos": {}})
                self.assertEqual(self.other.get(result.location).status_code, 404)
                self.assertEqual(self.request(self.other, background=True).location, result.location)
                second = self.request(self.other, 2, True)
                self.assertEqual(self.viewer.get(summary).json["videos"], {"00000000001": "running"})
                self.assertEqual(self.other.get(summary).json["videos"],
                                 {"00000000001": "running", "00000000002": "queued"})
                self.assertEqual(self.other.get(second.location).status_code, 202)
                post(self.client, "/settings/users/3", category=1, watch="allow",
                     download="deny", comments="deny")
                self.assertEqual(self.other.get(summary).status_code, 403)
            finally:
                release.set()
            self.assertEqual(self.finish(result.location).status_code, 204)
            self.assertEqual(self.finish(second.location, self.other).status_code, 403)
            mock.assert_called_once()
        self.assertIn("Failed", self.client.get("/settings/queue").text)
        self.assertNotIn("bob", self.viewer.get("/settings/queue").text)
        shared = self.other.get("/settings/queue").text
        self.assertIn("Shared request", shared)
        self.assertIn("00000000001", shared)
        self.assertNotIn("alice", shared)

    def test_admin_clear_queue_leaves_shared_download_running(self):
        started, release = Event(), Event()

        def download(**params):
            started.set()
            self.assertTrue(release.wait(5))

        path = "/settings/queue/clear"
        with patch.dict(self.app.extensions["downloads"].handlers, watch=download):
            running = self.request(self.viewer, background=True)
            try:
                self.assertTrue(started.wait(2))
                self.assertEqual(self.request(self.other, background=True).location, running.location)
                waiting = self.request(self.other, 2, True)
                self.assertEqual(self.request(self.viewer, 2, True).location, waiting.location)
                self.assertIn("Clear queue", self.client.get("/settings/queue").text)
                self.assertNotIn("Clear queue", self.viewer.get("/settings/queue").text)
                self.assertEqual(self.client.post(path).status_code, 403)
                self.assertEqual(post(self.viewer, path).status_code, 403)
                self.assertEqual(self.viewer.get(waiting.location).status_code, 202)
                self.assertEqual(post(self.client, path).location, "/settings/queue")
                self.assertEqual(self.viewer.get(waiting.location).status_code, 404)
                self.assertEqual(self.other.get(waiting.location).status_code, 404)
                self.assertEqual(self.other.get(running.location).status_code, 202)
                self.assertEqual(self.db.execute("SELECT count(*) FROM job_followers").fetchone()[0], 1)
            finally:
                release.set()
            self.assertEqual(self.finish(running.location, self.other).status_code, 204)

    def test_availability_uses_latest_watch_attempt_and_actual_file(self):
        def states():
            return self.client.get("/jobs/availability").json["videos"]

        with self.db:
            self.db.executemany("INSERT INTO jobs (user_id, kind, payload, state) VALUES (2, ?, ?, ?)", [
                ("watch", '{"video_id": "11111111111"}', "failed"),
                ("thumbnail", '{"video_id": "22222222222"}', "failed"),
                ("watch", '{"video_id": "33333333333"}', "done"),
            ])
        self.assertEqual(states(), {"11111111111": "failed"})
        with self.db:
            self.db.execute("""INSERT INTO jobs (user_id, kind, payload)
                               VALUES (2, 'watch', '{"video_id": "11111111111"}')""")
        self.assertEqual(states(), {"11111111111": "queued"})
        with self.db:
            self.db.execute("INSERT INTO videos (id, original) VALUES ('11111111111', 'original.webm')")
        self.assertEqual(states(), {"11111111111": "downloaded"})
        with self.db:
            self.db.execute("UPDATE jobs SET state = 'failed' WHERE state = 'queued'")
        self.assertEqual(states(), {"11111111111": "downloaded"})

    def test_limits_apply_across_sessions_to_groups_and_members(self):
        url = "/settings/limits"
        self.assertEqual(post(self.viewer, url, user_id=2, daily=1).status_code, 403)
        self.assertEqual(post(self.client, url, user_id=1, daily=0).status_code, 400)
        self.assertEqual(post(self.client, url, category_id=1, weekly=2).status_code, 302)
        post(self.client, url, user_id=2, hourly=1, daily=4)
        self.assertIn("alice", self.client.get(url).text)
        self.assertIn('role="alert"', post(self.client, url, user_id=2, daily=-1).text)
        with patch("backend.app.download", side_effect=OSError):
            self.assertEqual(self.request(self.viewer).status_code, 502)
            self.assertEqual(self.request(self.viewer, 2).status_code, 429)
            self.assertEqual(self.request(self.other).status_code, 502)
            self.assertEqual(self.request(self.other, 2).status_code, 429)
            self.assertEqual(self.request(self.client).status_code, 502)
            with self.db:
                self.db.execute("UPDATE jobs SET created = datetime('now', '-8 days')")
            self.assertEqual(self.request(self.viewer).status_code, 502)

    def test_restart_recovers_abandoned_job(self):
        with self.db:
            self.db.execute("""
                INSERT INTO jobs (user_id, kind, payload, state, heartbeat) VALUES
                (1, 'watch', '{"video_id":"11111111111"}', 'running', datetime('now', '-10 minutes'))
            """)
        with patch("backend.app.download", side_effect=OSError):
            self.app = create_api_app(self.app.config.copy())
            self.web = website_for(self.app)
            client = self.web.test_client()
            client.set_cookie("mytube", self.client.get_cookie("mytube").value)
            self.assertEqual(self.finish("/jobs/1", client).status_code, 502)
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(db.execute("SELECT state, attempt FROM jobs").fetchall(), [("failed", 1)])

    def test_burst_control_and_admin_exemption(self):
        with self.db:
            self.db.executemany("""
                INSERT INTO jobs (user_id, kind, payload, state) VALUES (?, 'watch', '{}', 'done')
            """, [(1,), (2,)] * 10)
        with patch("backend.app.download", side_effect=OSError):
            self.assertEqual(self.request(self.viewer).status_code, 429)
            self.assertEqual(self.request(self.client).status_code, 502)

    def test_cache_hits_do_not_consume_quota(self):
        key = "00000000001"
        folder = self.root / ("yt" + key)
        folder.mkdir()
        base = folder / folder.name
        for suffix in (".webm", ".jpg", ".en.vtt", ".dub.es.m4a"):
            base.with_suffix(suffix).write_bytes(b"saved")
        base.with_suffix(".info.json").write_text('{"title":"Already downloaded"}')
        self.viewer.get("/watch?v=" + key)
        self.assertEqual(post(self.client, "/settings/limits", category_id=1, daily=0).status_code, 302)
        with patch("subprocess.run") as run:
            self.assertEqual(self.request(self.viewer).status_code, 204)
            for asset, language in (("thumbnail", ""), ("subtitles", "en"), ("dub", "es")):
                url = f"/watch/{key}/{asset}"
                self.assertEqual(post(self.viewer, url, language=language).status_code, 204)
            self.assertEqual(post(self.viewer, f"/watch/{key}/metadata").status_code, 429)
            self.assertEqual(post(self.viewer, f"/watch/{key}/dub", language="de").status_code, 429)
            self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)
            run.assert_not_called()

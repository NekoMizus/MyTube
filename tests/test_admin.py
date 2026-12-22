from contextlib import closing
import sqlite3

from support import SignedInTest, login, post, signup


class EventTest(SignedInTest):
    def test_filter_actor_status_and_sensitive_input(self):
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.app.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(member.get("/settings/logs").status_code, 403)
        member.get("/?q=secret-keywords")
        login(self.app.test_client(), "viewer", password="secret-password")
        logs = self.client.get("/settings/logs").text
        self.assertIn("Library initialized", logs)
        self.assertIn("Sign-in failed", logs)
        self.assertIn("GET admin.logs", logs)
        self.assertNotIn("secret-", logs)
        self.assertNotIn(self.token, logs.partition("<main>")[2])
        filtered = self.client.get("/settings/logs?filter=1&kind=access&actor=2").text
        self.assertIn("GET admin.logs", filtered)
        self.assertNotIn("Library initialized", filtered)
        self.assertNotIn("POST admin.signups", filtered)
        self.assertIn("No events match", self.client.get("/settings/logs?filter=1").text)

    def test_cursor_keeps_filters(self):
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.executemany("INSERT INTO events (kind, action) VALUES ('system', ?)",
                           ((f"Item-{i:03}",) for i in range(101)))
        logs = self.client.get("/settings/logs?filter=1&kind=system").text
        self.assertIn("Item-100", logs)
        self.assertNotIn("Item-000", logs)
        self.assertIn("kind=system", logs)
        self.assertIn("Older events", logs)

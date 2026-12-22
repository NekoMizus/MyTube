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


class StorageTest(SignedInTest):
    def test_persistent_storage_and_protected_playback(self):
        from app import create_app
        from src.storage import staging, video_folder

        archive = self.root.parent / "archive"
        archive.mkdir()
        url = "/settings/storage"
        self.assertEqual(post(self.client, url, action="add", label="External",
                              path=archive).status_code, 302)
        self.assertEqual(post(self.client, url, action="assign", purpose="stage", id=1).status_code, 302)
        post(self.client, url, action="assign", purpose="yt", id=1)
        with self.app.app_context(), staging() as stage:
            from pathlib import Path
            self.assertEqual(Path(stage).parent, archive)
            folder = video_folder("11111111111")
            self.assertEqual(folder.parent, archive)
            folder.mkdir()
            (folder / (folder.name + ".mp4")).write_bytes(b"video")
        self.assertIn(b"11111111111", self.client.get("/").data)
        post(self.client, url, action="assign", purpose="yt", id=0)
        post(self.client, url, action="assign", purpose="stage", id=0)
        self.assertIn("unused locations", post(self.client, url, action="remove", id=1).text)
        with create_app(self.app.config.copy()).app_context():
            self.assertEqual(video_folder("11111111111").parent, archive)
            self.assertEqual(video_folder("22222222222").parent, self.root)
        with self.client.get("/media/11111111111/yt11111111111.mp4") as response:
            self.assertEqual(response.data, b"video")
        archive.rename(archive.with_name("offline"))
        self.assertIn("No local videos", self.client.get("/watch").text)
        self.assertFalse(archive.exists())

    def test_validation_and_authorization(self):
        url = "/settings/storage"
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.app.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(post(member, url, action="add", label="Test", path=self.root).status_code, 403)
        for path in ("relative", "/does-not-exist", self.root, self.app.static_folder):
            self.assertIn('role="alert"', post(self.client, url, action="add", label="Test", path=path).text)
        self.assertIn('role="alert"', post(self.client, url, action="assign", purpose="yt", id=777).text)

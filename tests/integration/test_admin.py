from contextlib import closing
import sqlite3

from support import SignedInTest, login, post, signup


class EventTest(SignedInTest):
    def test_filter_actor_status_and_sensitive_input(self):
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(member.get("/settings/logs").status_code, 403)
        member.get("/?q=secret-keywords")
        login(self.web.test_client(), "viewer", password="secret-password")
        logs = self.client.get("/settings/logs").text
        self.assertIn("Library initialized", logs)
        self.assertIn("Sign-in failed", logs)
        self.assertIn("GET api.logs", logs)
        self.assertNotIn("secret-", logs)
        self.assertNotIn(self.token, logs.partition("<main>")[2])
        filtered = self.client.get("/settings/logs?filter=1&kind=access&actor=2").text
        self.assertIn("GET api.logs", filtered)
        self.assertNotIn("Library initialized", filtered)
        self.assertNotIn("PUT api.set_signups", filtered)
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
        from backend.app import create_api_app
        from backend.storage import staging, video_folder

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
        with create_api_app(self.app.config.copy()).app_context():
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
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(post(member, url, action="add", label="Test", path=self.root).status_code, 403)
        for path in ("relative", "/does-not-exist", self.root, self.web.static_folder):
            self.assertIn('role="alert"', post(self.client, url, action="add", label="Test", path=path).text)
        self.assertIn('role="alert"', post(self.client, url, action="assign", purpose="yt", id=777).text)

    def test_first_download_routes_by_new_metadata_and_stays_pinned(self):
        from pathlib import Path
        from unittest.mock import patch
        from backend.storage import video_folder

        archive = self.root.parent / "concerts"
        archive.mkdir()
        url = "/settings/storage"
        post(self.client, url, action="add", label="Archive", path=archive)
        post(self.client, url, action="assign", purpose="topic", topic="Music", id=1)

        def fetch(temp, folder, kind):
            stage = Path(temp) / folder.name
            stage.mkdir()
            base = stage / folder.name
            if kind == "watch":
                base.with_suffix(".webm").write_bytes(b"video")
                base.with_suffix(".info.json").write_text('{"title":"Clip", "categories":["MUSIC"]}')
            else:
                self.assertEqual(kind, "metadata")
                base.with_suffix(".info.json").write_text('{"title":"Clip", "topic":"Other"}')

        headers = {"X-CSRF-Token": self.token, "X-MyTube": "watch"}
        with patch("backend.download.extract", side_effect=fetch):
            self.assertEqual(self.client.post("/watch/download/11111111111", headers=headers).status_code, 204)
            folder = archive / "yt11111111111"
            self.assertTrue((folder / (folder.name + ".webm")).is_file())
            self.assertFalse((self.root / folder.name).exists())
            self.assertEqual(post(self.client, "/watch/11111111111/metadata").status_code, 204)
        with self.app.app_context():
            self.assertEqual(video_folder("11111111111"), folder)
        with self.client.get("/media/11111111111/yt11111111111.webm") as result:
            self.assertEqual(result.data, b"video")

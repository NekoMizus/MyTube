import sqlite3
from unittest.mock import patch

from werkzeug.security import check_password_hash

from backend.app import create_api_app
from backend.notifications import queue_channel_checks
from support import PASSWORD, SignedInTest, csrf, login, post, signup, website_for


class DeletionTest(SignedInTest):
    def setUp(self):
        super().setUp()
        post(self.client, "/settings/signups", signup="open", category=1)
        self.member = self.web.test_client()
        signup(self.member, "member", "open")
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)
        self.form = dict(current=PASSWORD, confirm="delete", timing="later", days="17")

    def delete(self, **changes):
        return post(self.member, "/settings/delete", **{**self.form, **changes})

    def test_deletion_requires_member_session_password_confirmation_and_valid_timing(self):
        self.assertNotIn(b"/settings/delete", self.client.get("/settings").data)
        self.assertEqual(self.client.get("/settings/delete").status_code, 403)
        self.assertEqual(post(self.client, "/settings/delete", **self.form).status_code, 403)
        self.assertEqual(self.member.post("/settings/delete", data=self.form).status_code, 403)
        guest = self.web.test_client()
        self.assertEqual(guest.post("/settings/delete", data={**self.form, "csrf": csrf(guest, "/login")}).status_code, 401)
        self.assertIn(b"/settings/delete", self.member.get("/settings").data)
        self.assertIn(b"permanently", self.member.get("/settings/delete").data)
        for changes in (dict(current=""), dict(current="wrong", timing="now"), dict(confirm=""),
                        dict(timing=""), dict(timing=["now", "later"]), dict(days=""), dict(days=0),
                        dict(days=-1), dict(days="1.1"), dict(days=366), dict(days=["1", "2"])):
            response = self.delete(**changes)
            self.assertIn(b'role="alert"', response.data)
            self.assertNotIn(PASSWORD.encode(), response.data)
        self.assertEqual(self.db.execute("SELECT count(*) FROM account_deletions").fetchone(), (0,))
        self.assertEqual(self.member.get("/settings").status_code, 200)
        with self.db:
            self.db.executemany("INSERT INTO auth_attempts SELECT source, attempted FROM auth_attempts LIMIT 1",
                                [()] * 20)
        self.assertEqual(self.delete(timing="now").status_code, 429)
        self.assertEqual(self.member.get("/settings").status_code, 200)

    def test_immediate_deletion_removes_member_data_and_keeps_shared_content(self):
        other = self.web.test_client()
        login(other, "member")
        self.db.executescript("""
            INSERT INTO user_styles VALUES (2, 'body {}');
            INSERT INTO playlists (id, source, owner_id, title)
                VALUES ('a','local',2,'Mine'), ('b','local',1,'Other'), ('c','yt',NULL,'Shared');
            INSERT INTO playlist_orders (playlist_id, viewer, mode) VALUES ('c',2,'popular'), ('c',1,'latest');
            INSERT INTO videos (id) VALUES ('test');
            INSERT INTO channels (id, name) VALUES ('one','One'), ('both','Both');
            INSERT INTO channel_bells (user_id, channel_id) VALUES (2,'one'), (2,'both'), (1,'both');
            INSERT INTO upload_events (channel_id, video_id) VALUES ('one','a'), ('both','b');
            INSERT INTO playlist_items (playlist_id, video_id, position) VALUES ('a','test',1);
            INSERT INTO exclusions (scope, kind, target, label)
                VALUES ('mine:2','video','test',''), ('user:2','video','test',''), ('mine:1','video','test','');
            INSERT INTO rule_policy VALUES ('user:2','test',1,1,5);
            INSERT INTO signal_consent (user_id,rule,mode) VALUES (2,'test','record');
            INSERT INTO signal_samples (user_id,rule,sample,video_id,value) VALUES (2,'test','sample','test',5);
            INSERT INTO jobs (user_id,category_id,kind,payload,state) VALUES (2,1,'watch','{}','done');
            INSERT INTO job_followers VALUES (1,1);
        """)
        self.assertEqual(self.delete(timing="now", user_id=1).location, "/login")
        self.assertIn(b"permanently deleted", self.member.get("/login").data)
        self.assertIn("/login", other.get("/settings").location)
        self.assertIn(b"Incorrect", login(other, "member").data)
        self.assertEqual(self.db.execute("SELECT username FROM users").fetchall(), [("owner",)])
        for table in ("account_deletions", "user_styles", "playlist_items", "rule_policy", "signal_samples"):
            self.assertEqual(self.db.execute(f"SELECT * FROM {table}").fetchall(), [], table)
        self.assertEqual(self.db.execute("SELECT scope FROM exclusions").fetchall(), [("mine:1",)])
        self.assertEqual(self.db.execute("SELECT id FROM playlists ORDER BY id").fetchall(), [("b",), ("c",)])
        self.assertEqual(self.db.execute("SELECT viewer FROM playlist_orders").fetchall(), [(1,)])
        self.assertEqual(self.db.execute("SELECT id FROM videos").fetchall(), [("test",)])
        self.assertEqual(self.db.execute("SELECT channel_id FROM upload_events").fetchall(), [("both",)])
        self.assertEqual(self.db.execute("SELECT user_id, category_id FROM jobs").fetchall(), [(None, 1)])
        self.assertEqual(self.db.execute("SELECT * FROM job_followers").fetchall(), [(1, 1)])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(signup(other, "member", "open").status_code, 302)

    def test_recovery_requires_fresh_login_and_preserves_data_across_restart(self):
        other = self.web.test_client()
        login(other, "member")
        post(self.member, "/settings/appearance", css="body {}")
        self.assertEqual(self.delete().location, "/login")
        deadline, remaining = self.db.execute("""
            SELECT deadline, julianday(deadline) - julianday('now') FROM account_deletions
        """).fetchone()
        self.assertAlmostEqual(remaining, 17, places=3)
        self.assertIn(deadline, self.member.get("/login").text)
        self.assertIn("/login", other.get("/settings").location)
        self.assertIn(b"unavailable", signup(other, "member", "open").data)
        self.assertIn(b"Incorrect", login(other, "member", "wrong").data)
        self.assertEqual(self.db.execute("SELECT deadline FROM account_deletions").fetchone(), (deadline,))
        fresh = website_for(create_api_app(self.app.config.copy())).test_client()
        self.assertEqual(login(fresh, "member").location, "/settings")
        self.assertIn(b"deletion canceled", fresh.get("/settings").data)
        self.assertEqual(fresh.get("/settings/custom.css").data, b"body {}")
        self.assertIsNone(self.db.execute("SELECT * FROM account_deletions").fetchone())
        self.assertIn("/login", other.get("/settings").location)

    def test_expired_account_cannot_be_recovered(self):
        self.delete(days=1)
        with self.db:
            self.db.execute("UPDATE account_deletions SET deadline = CURRENT_TIMESTAMP")
        self.assertIn(b"Incorrect", login(self.member, "member").data)
        self.assertIsNone(self.db.execute("SELECT * FROM users WHERE id = 2").fetchone())

    def test_periodic_cleanup_and_startup_catch_up_without_login(self):
        for startup in (False, True):
            self.delete(days=365)
            with self.db:
                self.db.execute("UPDATE account_deletions SET deadline = datetime('now', '-1 second')")
            if startup:
                create_api_app(self.app.config.copy())
            else:
                with self.app.app_context():
                    queue_channel_checks()
            self.assertIsNone(self.db.execute("SELECT * FROM users WHERE username = 'member'").fetchone())
            self.assertEqual(signup(self.member, "member", "open").status_code, 302)

    def test_login_started_before_deletion_cannot_cancel_it(self):
        def schedule_during_login(hashed, password):
            with patch("backend.auth.check_password_hash", check_password_hash):
                self.assertEqual(self.delete().location, "/login")
            return check_password_hash(hashed, password)

        with patch("backend.auth.check_password_hash", schedule_during_login):
            self.assertIn(b"Incorrect", login(self.web.test_client(), "member").data)
        self.assertIsNotNone(self.db.execute("SELECT deadline FROM account_deletions").fetchone())
        self.assertIsNone(self.db.execute("SELECT * FROM sessions WHERE user_id = 2").fetchone())

    def test_revoked_session_cannot_finish_deletion(self):
        def revoke_during_verification(hashed, password):
            with self.db:
                self.db.execute("DELETE FROM sessions WHERE user_id = 2")
            return check_password_hash(hashed, password)

        with patch("backend.auth.check_password_hash", revoke_during_verification):
            self.assertEqual(self.delete(timing="now").status_code, 409)
        self.assertIsNotNone(self.db.execute("SELECT 1 FROM users WHERE id = 2").fetchone())
        self.assertIsNone(self.db.execute("SELECT * FROM account_deletions").fetchone())

    def test_upgrade_preserves_existing_downloads_and_followers(self):
        self.db.executescript("""
            DROP TABLE account_deletions;
            DROP TABLE job_followers;
            DROP TABLE jobs;
            CREATE TABLE jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users,
                category_id INTEGER, kind TEXT, payload TEXT, state TEXT, created TEXT, heartbeat TEXT,
                attempt INTEGER, result TEXT, status INTEGER
            );
            CREATE TABLE job_followers (job_id INTEGER REFERENCES jobs, user_id INTEGER REFERENCES users);
            INSERT INTO jobs VALUES (41,2,1,'watch','{}','done',CURRENT_TIMESTAMP,NULL,1,'""',204);
            INSERT INTO job_followers VALUES (41,1);
        """)
        app = create_api_app(self.app.config.copy())
        member = website_for(app).test_client()
        member.set_cookie("mytube", self.member.get_cookie("mytube").value)
        self.assertEqual(post(member, "/settings/delete", **{**self.form, "timing": "now"}).location, "/login")
        self.assertEqual(self.db.execute("SELECT id, user_id, status FROM jobs").fetchall(), [(41, None, 204)])
        self.assertEqual(self.db.execute("SELECT * FROM job_followers").fetchall(), [(41, 1)])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

import sqlite3

from support import SignedInTest, csrf, post, signup


class ExportTest(SignedInTest):
    def setUp(self):
        super().setUp()
        post(self.client, "/settings/signups", signup="open", category=1)
        self.member = self.app.test_client()
        signup(self.member, "member", "open")
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)

    def test_download_requires_a_live_session_and_csrf(self):
        guest = self.app.test_client()
        url = "/settings/export"
        self.assertEqual(guest.post(url, data={"csrf": csrf(guest, "/login")}).status_code, 401)
        self.assertEqual(self.member.get(url).status_code, 405)
        self.assertEqual(self.member.post(url).status_code, 403)
        token = csrf(self.member)
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE user_id = 2")
        response = self.member.post(url, data={"csrf": token})
        # A revoked session also loses its CSRF token.
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("Content-Disposition", response.headers)

    def test_member_can_export_without_library_access(self):
        self.db.executescript("""
            UPDATE users SET watch = 0, custom_css = 0 WHERE id = 2;
            INSERT INTO user_styles VALUES (1, 'private-admin-style'), (2, 'body { color: red }');
            INSERT INTO search_preferences VALUES (2, 'tabbed');
            INSERT INTO download_limits (user_id, daily) VALUES (2, 3);
            INSERT INTO channels (id, name) VALUES ('one', 'One'), ('two', 'Two');
            INSERT INTO channel_bells (user_id, channel_id, seen) VALUES (1, 'one', 0), (2, 'two', 4);
            INSERT INTO videos (id) VALUES ('a'), ('b');
            INSERT INTO rule_preferences VALUES (1, 'likes', 5), (2, 'likes', 3);
            INSERT INTO rule_policy VALUES ('user:2', 'likes', 1, 1, 4), ('all', 'history', 1, 1, 5);
            INSERT INTO signal_consent VALUES (2, 'completion', 'keep', 'private-revision');
            INSERT INTO signal_samples (user_id, rule, sample, video_id, value)
                VALUES (2, 'completion', 'play', 'a', 80);
            INSERT INTO exclusions (scope, kind, target, label, visible) VALUES
                ('mine:1', 'video', 'private-admin-video', '', 1), ('mine:2', 'video', 'b', '猫', 1),
                ('user:2', 'channel', 'one', 'Locked', 1),
                ('user:2', 'channel', 'private-hidden-policy', '', 0);
            INSERT INTO events (user_id, kind, action) VALUES
                (1, 'admin', 'private-admin-event'), (2, 'account', 'My event');
        """)
        self.assertIn(b'/settings/export', self.member.get("/settings").data)
        response = post(self.member, "/settings/export", user_id=1)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/json")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertIn(".json", response.headers["Content-Disposition"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        for key in ("private-", "password_hash", "digest", "secret", "csrf", "revision"):
            self.assertNotIn(key, response.text)
        data = response.json
        self.assertEqual(data["account"]["username"], "member")
        self.assertFalse(data["account"]["permissions"]["watch"])
        self.assertEqual(data["account"]["download_limits"]["daily"], 3)
        self.assertEqual(data["preferences"]["custom_css"], "body { color: red }")
        self.assertEqual(data["preferences"]["search_layout"], "tabbed")
        self.assertEqual(data["channel_bells"], [{"channel_id": "two", "since": None, "seen": 4}])
        rules = data["recommendations"]
        self.assertEqual(rules["preferences"]["likes"], 3)
        self.assertEqual(rules["consent"], {"completion": "keep"})
        self.assertEqual(rules["samples"][0]["value"], 80)
        self.assertEqual([item["label"] for item in rules["exclusions"]], ["猫"])
        self.assertEqual([item["label"] for item in rules["locked_exclusions"]], ["Locked"])
        self.assertEqual(rules["rule_limits"], [{"rule": "likes", "enabled": 1, "minimum": 1, "maximum": 4}])
        self.assertIn("My event", [row["action"] for row in data["activity"]])

    def test_admin_gets_only_own_playlists_orders_and_downloads(self):
        self.db.executescript("""
            INSERT INTO playlists (id, source, owner_id, title) VALUES
                ('mine', 'local', 1, 'My list'), ('other', 'local', 2, 'Another list'), ('shared', 'yt', NULL, 'Shared');
            UPDATE playlists SET view_count = 9007199254740993 WHERE id = 'mine';
            INSERT INTO videos (id) VALUES ('a'), ('b');
            INSERT INTO playlist_items VALUES
                (1, 'mine', 'a', 2), (2, 'mine', 'a', 0), (3, 'mine', 'b', 1), (4, 'other', 'b', 0);
            INSERT INTO playlist_orders VALUES
                ('mine', 0, 'custom', '[1,2,3]'), ('shared', 1, 'popular', '[]'), ('mine', 2, 'latest', '[]');
            INSERT INTO jobs (id, user_id, kind, payload, state, result) VALUES
                (1, 1, 'watch', '{"video_id":"a"}', 'done', '"private-result"'),
                (2, 2, 'watch', '{"video_id":"b"}', 'done', NULL),
                (3, 2, 'watch', '{"video_id":"private-video"}', 'done', NULL);
            INSERT INTO job_followers VALUES (2, 1);
        """)
        self.assertIn(b'/settings/export', self.client.get("/settings").data)
        response = post(self.client, "/settings/export", user_id=2)
        self.assertNotIn("private-", response.text)
        self.assertNotIn("Another list", response.text)
        data = response.json
        self.assertTrue(data["account"]["admin"])
        self.assertEqual(len(data["playlists"]), 1)
        playlist = data["playlists"][0]
        self.assertEqual(playlist["view_count"], "9007199254740993")
        self.assertEqual([item["video_id"] for item in playlist["items"]], ["a", "b", "a"])
        self.assertEqual(playlist["shared_order"]["sequence"], [1, 2, 3])
        self.assertEqual(data["playlist_orders"], [{"playlist_id": "shared", "mode": "popular", "sequence": []}])
        self.assertEqual([job["request"]["video_id"] for job in data["downloads"]], ["a", "b"])
        self.assertEqual([job["requested_by_me"] for job in data["downloads"]], [True, False])

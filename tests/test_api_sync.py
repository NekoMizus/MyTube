from api_support import PASSWORD, SessionTest
from backend.accounts import database
from backend.duplicates import merge_videos, review_report

PATH = "/me/sync"
VIDEO = "11111111111"
WATCH = {"kind": "watch", "video_id": VIDEO}
SEARCH = {"kind": "search", "query": "private search 猫"}
PROGRESS = {"kind": "progress", "video_id": VIDEO, "seconds": 42.25}
RATING = {"kind": "rating", "video_id": VIDEO, "value": -1}
SAVED = {"kind": "saved", "video_id": "nv:sm9", "preview": {"title": "Test", "channel": "Channel"}}
SUBSCRIPTION = {"kind": "subscription", "channel": "@example"}
COMMENT = {"kind": "comment", "video_id": VIDEO, "id": "test-1", "text": "Private note",
           "parent": "root", "timestamp": 1700000000.5}


class SyncTest(SessionTest):
    def enable(self):
        result = self.send(PATH, {"enabled": True}, "PUT")
        self.assertEqual(result.status_code, 200, result.text)
        self.generation = result.json["generation"]
        return self.generation

    def write(self, *changes, headers=None, **fields):
        return self.send(PATH, {"generation": self.generation, "changes": changes, **fields}, "PATCH", headers)

    def test_two_devices_private_changes_merge_and_erase(self):
        self.assertIsNone(self.get("/me").json["sync_generation"])
        self.assertIsNone(self.get(PATH).json["generation"])
        self.assertEqual(self.send(PATH, {"enabled": False}, "PUT").status_code, 400)
        self.assertEqual(self.send(PATH, {"generation": "x", "changes": [WATCH]}, "PATCH").status_code, 409)
        old = self.enable()
        self.assertEqual(self.enable(), old)
        phone = {"Authorization": "Bearer " + self.login("owner").json["token"]}
        self.assertEqual(self.get("/me", phone).json["sync_generation"], old)
        changes = [WATCH, SEARCH, PROGRESS, RATING, SAVED, SUBSCRIPTION, COMMENT]
        saved = self.write(*changes)
        self.assertEqual(saved.status_code, 200, saved.text)
        revision = saved.json["revision"]
        self.assertEqual(self.get(PATH, phone).json["items"], changes)
        self.assertEqual(self.get(PATH + "?since=" + revision, phone).status_code, 204)
        self.assertEqual(self.write(dict(PROGRESS, seconds=30), headers=phone).status_code, 200)
        self.assertEqual(self.write(PROGRESS, merge=True).status_code, 200)
        updated = self.get(PATH + "?since=" + revision).json["items"]
        self.assertEqual(updated[-1], dict(PROGRESS, seconds=30))
        self.assertEqual(len(updated), len(changes))
        self.assertEqual(self.get("/me/export").json["sync"]["items"], updated)
        self.assertEqual(self.get("/me/export").text.count(old), 0)
        self.assertNotIn("Private note", self.get("/admin/logs").text)
        self.assertNotIn("private search", self.get("/admin/logs").text)
        self.assertEqual(self.write(dict(PROGRESS, seconds=0), dict(RATING, value=0),
                                    dict(SUBSCRIPTION, remove=True), {"kind": "saved", "video_id": "nv:sm9",
                                                                     "remove": True}).status_code, 200)
        self.assertEqual(self.get(PATH, phone).json["items"], [WATCH, SEARCH, COMMENT])
        self.assertEqual(self.send(PATH, {"generation": old}, "DELETE", phone).status_code, 204)
        self.assertIsNone(self.get(PATH).json["generation"])
        self.assertEqual(self.write(WATCH).status_code, 409)
        self.assertNotEqual(self.enable(), old)
        self.assertEqual(self.write(WATCH, generation=old).status_code, 409)
        self.assertEqual(self.send(PATH, {"generation": old}, "DELETE").status_code, 409)
        self.assertEqual(self.get(PATH).json["items"], [])

    def test_owner_only_live_permissions_and_deletion(self):
        member = self.headers = self.member()
        app = self.token(["comments:read", "playlists:write"])
        self.enable()
        self.assertNotIn("sync_generation", self.get("/me", app).json)
        for method in ("GET", "PATCH", "PUT", "DELETE"):
            self.assertEqual(self.send(PATH, {}, method, app).status_code, 403)
            self.assertEqual(self.send(PATH, {}, method, {}).status_code, 401)
        revision = self.write(COMMENT).json["revision"]
        self.assertEqual(self.get(PATH, self.owner).json["items"], [])
        self.assertEqual(self.write(SEARCH, headers=self.owner).status_code, 409)
        self.assertNotIn("Private note", self.get("/me/export", self.owner).text)
        self.send("/admin/users/2", {"overrides": {"comments": "deny"}}, "PATCH", self.owner)
        self.assertEqual(self.write(WATCH, COMMENT).status_code, 403)
        self.assertEqual(self.get(PATH + "?since=" + revision).json["items"], [])
        self.send("/admin/users/2", {"overrides": {"watch": "deny"}}, "PATCH", self.owner)
        self.assertEqual(self.get(PATH).status_code, 403)
        self.assertEqual(self.write(WATCH).status_code, 403)
        self.assertEqual(self.get("/me/export").json["sync"]["items"], [COMMENT])
        self.assertEqual(self.send("/me", {"confirm": "delete", "days": 0, "current": PASSWORD},
                                   "DELETE", member).status_code, 200)
        with self.app.app_context():
            for table in ("account_sync", "sync_items", "sync_receipts"):
                self.assertFalse(database().execute(f"SELECT 1 FROM {table}").fetchone())

    def test_erase_remains_available_after_losing_library_access(self):
        self.headers = self.member()
        generation = self.enable()
        self.write(WATCH, SEARCH, batch="before-access-change")
        self.send("/admin/users/2", {"overrides": {"watch": "deny"}}, "PATCH", self.owner)
        self.assertEqual(self.send(PATH, {"enabled": True}, "PUT").status_code, 403)
        self.assertEqual(self.send(PATH, {"generation": generation}, "DELETE").status_code, 204)
        self.assertEqual(self.get("/me/export").json["sync"], {"enabled": False, "items": []})
        with self.app.app_context():
            self.assertFalse(database().execute("SELECT 1 FROM sync_receipts").fetchone())

    def test_pause_clear_order_and_pagination(self):
        self.enable()
        watches = [dict(WATCH, video_id=f"{i:011}") for i in range(101)]
        self.assertEqual(self.write(*watches, *[dict(SEARCH, query=f"q{i}") for i in range(120)]).status_code, 200)
        result = []
        after = 0
        while after is not None:
            page = self.get(PATH + "?after=" + str(after)).json
            result.extend(page["items"])
            after = page["next"]
        self.assertEqual(result, watches + [dict(SEARCH, query=f"q{i}") for i in range(20, 120)])
        pause = {"kind": "pause", "history": "watch", "paused": True}
        self.write(pause, {"kind": "clear", "history": "watch"}, WATCH, PROGRESS,
                   {"kind": "clear", "history": "search"}, SEARCH)
        self.assertEqual(self.get(PATH).json["items"], [pause, PROGRESS, SEARCH])
        self.write(dict(pause, paused=False), WATCH, watches[0], WATCH, dict(SEARCH, remove=True))
        self.assertEqual(self.get(PATH).json["items"], [PROGRESS, dict(pause, paused=False), watches[0], WATCH])
        self.write(dict(WATCH, remove=True))
        self.assertNotIn(WATCH, self.get(PATH).json["items"])

    def test_retry_after_lost_response_does_not_restore_cleared_history(self):
        self.enable()
        self.assertEqual(self.write(WATCH, batch="play-1").status_code, 200)
        self.write({"kind": "clear", "history": "watch"})
        self.assertEqual(self.write(WATCH, batch="play-1").status_code, 200)
        self.assertEqual(self.get(PATH).json["items"], [])
        self.assertEqual(self.write({}, batch="play-2").status_code, 400)
        self.assertEqual(self.write(WATCH, batch="play-2").status_code, 200)
        self.assertEqual(self.get(PATH).json["items"], [WATCH])

    def test_edits_replies_and_merges_do_not_change_public_comments(self):
        self.enable()
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO videos(id, original) VALUES (?, 'video.webm')", [(VIDEO,), ("nv:sm9",)])
        reply = dict(COMMENT, id="test-2", parent=COMMENT["id"], text="Reply")
        self.write(WATCH, dict(RATING, video_id="nv:sm9", value=1), RATING, COMMENT, reply)
        self.write(dict(COMMENT, text="Edited"))
        self.assertEqual(self.get("/videos/" + VIDEO + "/comments").json["items"], [])
        self.assertEqual(self.get(PATH).json["items"][-1]["text"], "Edited")
        with self.app.app_context(), database() as db:
            merge_videos(db, "nv:sm9", VIDEO)
        items = self.get(PATH).json["items"]
        self.assertEqual([v["video_id"] for v in items], ["nv:sm9"] * 4)
        self.assertEqual(items[1]["value"], -1)
        self.write({"kind": "comment", "video_id": VIDEO, "id": COMMENT["id"], "remove": True})
        self.assertEqual(self.get(PATH).json["items"], items[:2])

    def test_remove_entire_private_thread_is_atomic_and_scoped(self):
        member = self.member()
        generation = self.send(PATH, {"enabled": True}, "PUT", member).json["generation"]
        self.enable()
        thread = [COMMENT, dict(COMMENT, id="reply", parent=COMMENT["id"]),
                  dict(COMMENT, id="nested", parent="reply"), dict(COMMENT, id="deep", parent="nested")]
        others = [dict(COMMENT, id="another"), *[dict(row, video_id="nv:sm9") for row in thread]]
        self.assertEqual(self.write(*thread, headers=member, generation=generation).status_code, 200)
        revision = self.write(*thread, *others).json["revision"]
        remove = {"kind": "comment", "video_id": VIDEO, "id": COMMENT["id"], "remove": True}
        self.assertEqual(self.write(remove, {}).status_code, 400)
        self.assertEqual(self.get(PATH).json["items"], thread + others)
        self.assertEqual(self.write(remove, batch="delete").status_code, 200)
        self.assertEqual(self.get(PATH + "?since=" + revision).json["items"], others)
        self.assertEqual(self.get(PATH, member).json["items"], thread)
        self.write(COMMENT)
        self.write(remove, batch="delete")
        self.assertEqual(self.get(PATH).json["items"], others + [COMMENT])

    def test_remove_cyclic_private_replies(self):
        self.enable()
        self.assertEqual(self.write(dict(COMMENT, parent="child"), dict(COMMENT, id="child", parent=COMMENT["id"]),
                                    dict(COMMENT, id="nested", parent="child")).status_code, 200)
        remove = {"kind": "comment", "video_id": VIDEO, "id": COMMENT["id"], "remove": True}
        self.assertEqual(self.write(remove).status_code, 200)
        self.assertEqual(self.get(PATH).json["items"], [])

    def test_channel_merge_moves_old_subscription_and_accepts_stale_removal(self):
        self.enable()
        self.write(SUBSCRIPTION, dict(SUBSCRIPTION, channel="old"))
        with self.app.app_context():
            with database() as db:
                db.executemany("INSERT INTO channels(id, name, handle) VALUES (?, 'Test', ?)",
                               [("old", "@example"), ("new", "@current")])
                db.execute("INSERT INTO channel_reports(first_id, second_id) VALUES ('new', 'old')")
            review_report(1, "combined", "new", channel=True)
        self.assertEqual(self.get(PATH).json["items"], [dict(SUBSCRIPTION, channel="new")])
        self.write(dict(SUBSCRIPTION, remove=True))
        self.assertEqual(self.get(PATH).json["items"], [])

    def test_rejects_invalid_batches_atomically(self):
        self.enable()
        for bad in (None, 5, {}, {"kind": []}, dict(SEARCH, query=" "), dict(WATCH, video_id="bad"),
                    dict(PROGRESS, seconds=True), dict(PROGRESS, seconds=-10), dict(RATING, value=2),
                    dict(SAVED, preview={"title": "a", "channel": "c", "url": "secret"}),
                    dict(SUBSCRIPTION, channel=None), dict(COMMENT, text=""), dict(COMMENT, timestamp=False),
                    dict(COMMENT, author="other"), dict(COMMENT, id="root"), dict(WATCH, user_id=2)):
            self.assertEqual(self.write(WATCH, bad).status_code, 400, bad)
        self.assertEqual(self.write().status_code, 400)
        self.assertEqual(self.write(*([WATCH] * 501)).status_code, 400)
        self.assertEqual(self.write(*[dict(COMMENT, id=str(i), text="a" * 10_000)
                                      for i in range(53)]).status_code, 413)
        self.assertEqual(self.get(PATH + "?since=bad").status_code, 400)
        self.assertEqual(self.get(PATH + "?after=-1").status_code, 400)
        self.assertEqual(self.write(WATCH, batch="").status_code, 400)
        self.assertEqual(self.write(dict(WATCH, remove=True), merge=True).status_code, 400)
        self.assertEqual(self.get(PATH).json["items"], [])

    def test_merged_subscriptions_keep_distinct_handles_and_follow_repeated_merges(self):
        self.enable()

        def sub(key):
            return dict(kind="subscription", channel=key)

        self.write(sub("@Example"), sub("@example"), sub("old"), sub("@shared"), sub("@kept"))
        with self.app.app_context():
            with database() as db:
                db.executemany("INSERT INTO channels(id, name, handle) VALUES (?, 'Test', ?)", [
                    ("old", "@Example"), ("other", "@example"), ("new", "@kept"),
                    ("last", "@shared"), ("distinct", "@shared")])
                db.execute("INSERT INTO channel_reports(first_id, second_id) VALUES ('new','old'), ('last','new')")
            review_report(1, "tabs", "new", channel=True)
            review_report(2, "combined", "last", channel=True)
        self.assertCountEqual(self.get(PATH).json["items"], [sub("last"), sub("@example"), sub("@shared")])
        self.write(dict(sub("@example"), remove=True))
        self.assertCountEqual(self.get(PATH).json["items"], [sub("last"), sub("@shared")])
        self.write(dict(sub("old"), remove=True))
        self.assertEqual(self.get(PATH).json["items"], [sub("@shared")])
        self.write(sub("old"), sub("@Example"), sub("@kept"))
        self.assertCountEqual(self.get(PATH).json["items"], [sub("last"), sub("@shared")])

    def test_startup_repairs_existing_groups_for_each_subscriber(self):
        from backend.app import create_api_app

        accounts = [self.owner, self.member(), self.register("third", "open"), self.register("fourth", "open")]
        for headers, targets in zip(accounts, [("old",), ("kept",), ("old", "kept"), ()]):
            generation = self.send(PATH, {"enabled": True}, "PUT", headers).json["generation"]
            if targets:
                changes = [dict(kind="subscription", channel=key) for key in targets]
                self.assertEqual(self.send(PATH, dict(generation=generation, changes=changes),
                                           "PATCH", headers).status_code, 200)
        with self.app.app_context(), database() as db:
            db.executescript("""
                INSERT INTO channels(id, name) VALUES ('old','Old'), ('kept','New');
                INSERT INTO channel_merges VALUES ('old','kept','combined');
            """)
        self.app = create_api_app(self.app.config)
        self.remote = self.app.test_client(use_cookies=False)
        for headers in accounts[:3]:
            self.assertEqual(self.get(PATH, headers).json["items"], [dict(kind="subscription", channel="kept")])
        self.assertEqual(self.get(PATH, accounts[3]).json["items"], [])

import json
from unittest.mock import patch

from api_support import SessionTest
from backend.accounts import database
from backend.youniverse import PAGE


class PagingTest(SessionTest):
    def pages(self, path, limit=100, headers=None):
        items = []
        separator = "&" if "?" in path else "?"
        while True:
            offset = len(items)
            result = self.get(f"{path}{separator}limit={limit}&offset={offset}", headers)
            self.assertEqual(result.status_code, 200, result.text)
            page = result.json
            self.assertEqual(page["pagination"]["offset"], offset)
            items.extend(page["items"])
            if not page["pagination"]["more"]:
                return items
            self.assertEqual(len(page["items"]), limit)
            self.assertLess(len(items), 2000)

    def test_batch_search_is_not_limited_to_the_home_sample(self):
        # Match both the title and creator, including creators beyond the first ten.
        total = PAGE + 61
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO seed_channels(id, name) VALUES (?, ?)",
                           [(f"UC{i:022}", f"Sparrow studio {i}") for i in range(13)])
            db.executemany("""
                INSERT INTO seed_videos(id, title, topic, channel_id, tags) VALUES (?, ?, 'Birds', ?, '[]')
            """, [(f"{i:011}", f"Sparrow {i}", f"UC{i % 13:022}") for i in range(total)])
            db.execute("INSERT INTO videos(id, title, original) VALUES ('00000000042', 'Local Sparrow', 'x.webm')")
            db.execute("INSERT INTO related_videos(video_id, position, id, title) VALUES "
                       "('00000000042', 1, '00000000045', 'Related Sparrow'), "
                       "('00000000042', 2, '99999999999', 'Other Sparrow')")
        keys = [f"{i:011}" for i in range(total)]
        for indexed in {self.app.extensions["seed_fts"], False}:
            with self.subTest(indexed=indexed), patch.dict(self.app.extensions, seed_fts=indexed):
                found = self.pages("/search?q=Sparrow")
                self.assertEqual([v["id"] for v in found], [keys[42], *keys[:42], *keys[43:], "99999999999"])
                self.assertEqual(found[0]["title"], "Local Sparrow")
                self.assertCountEqual([v["id"] for v in self.pages("/search?q=studio")], keys)
                self.assertEqual([v["id"] for v in self.pages("/search?q=Birds")], keys)
                self.assertEqual(self.get("/search?q=Sparrow&offset=302").json["items"], [])
        self.assertEqual([v["id"] for v in self.pages("/search?q=Sparrow", headers=self.member())], [keys[42]])

    def test_historical_search_matches_use_current_downloads_and_previews(self):
        keys = ["11111111111", "22222222222"]
        for key in keys:
            folder = self.root / ("yt" + key)
            folder.mkdir()
            (folder / (folder.name + ".mp4")).write_bytes(b"movie")
            (folder / (folder.name + ".info.json")).write_text(json.dumps({"title": "Current " + key}))
        self.assertEqual(len(self.pages("/search?q=Current")), 2)
        with self.app.app_context(), database() as db:
            db.executescript("""
                INSERT INTO seed_videos(id, channel_id, title, tags)
                    VALUES ('11111111111', 'studio', 'Historical title', '[]');
                INSERT INTO related_videos(video_id, position, id, title) VALUES
                    ('22222222222', 0, '11111111111', 'Historical repeat'),
                    ('11111111111', 1, '22222222222', 'Historical suggestion');
            """)
        results = self.pages("/search?q=Historical", 1)
        self.assertEqual([v["id"] for v in results], keys)
        for item in results:
            self.assertEqual(item["title"], "Current " + item["id"])
            self.assertTrue(item["downloaded"])
            with self.remote.get(item["preview_url"]) as preview:
                self.assertEqual(preview.data, b"movie")
        self.assertEqual(self.pages("/search?q=Historical", headers=self.member()), [])

    def test_imported_search_combines_words_across_creator_title_and_topic(self):
        with self.app.app_context(), database() as db:
            db.executescript("""
                INSERT INTO seed_channels(id, name) VALUES ('a', 'Example Films CAFÉ'), ('b', 'Other');
                INSERT INTO channels(id, name) VALUES ('b', 'Example Studio');
                INSERT INTO seed_videos(id, title, topic, channel_id, tags) VALUES
                    ('11111111111', 'Sparrow', 'Birds', 'b', '[]'),
                    ('22222222222', 'Sparrow', 'Birds', 'a', '[]'),
                    ('33333333333', 'Finch', 'Birds', 'a', '[]'),
                    ('44444444444', 'Sparrow', 'Birds', 'other', '[]');
            """)
        for indexed in {self.app.extensions["seed_fts"], False}:
            with patch.dict(self.app.extensions, seed_fts=indexed):
                for query in ("Example+Sparrow", "Sparrow+Example", "BIRDS+example+Sparrow", "sparrow+birds+example"):
                    with self.subTest(indexed=indexed, query=query):
                        items = self.pages("/search?q=" + query, 1)
                        self.assertEqual([v["id"] for v in items], ["22222222222", "11111111111"])
                self.assertEqual(self.pages("/search?q=Example+Sparrow+missing"), [])
                self.assertEqual([v["id"] for v in self.pages("/search?q=caf%C3%A9+sparrow")], ["22222222222"])

    def test_related_pages_match_watch_across_batches(self):
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO videos(id, title, original) VALUES (?, ?, 'a.webm')",
                           [(f"{i:011}", f"{'Cat' if i % 2 == 0 else 'Dog'} {i}") for i in range(210)])
            db.executescript("""
                INSERT INTO related_videos(video_id, position, id, title) VALUES
                    ('00000000000', 0, '00000000209', 'Old'), ('00000000000', 1, '00000000209', 'Repeat'),
                    ('00000000000', 2, '99999999999', 'Remote');
                INSERT INTO playlists(id, source, title) VALUES ('yt1', 'yt', 'List');
                INSERT INTO playlist_items(playlist_id, video_id, position) VALUES
                    ('yt1', '00000000000', 0), ('yt1', '00000000101', 1);
                INSERT INTO comments(video_id, position, id, author) VALUES
                    ('00000000000', 0, 'a', 'Viewer'), ('00000000207', 0, 'b', 'Viewer');
                INSERT INTO channels(id, name) VALUES ('channel', 'Channel');
                UPDATE videos SET channel_id = 'channel' WHERE id IN ('00000000000', '00000000208');
                UPDATE videos SET uploader_id = '@studio' WHERE id = '00000000208';
                UPDATE videos SET uploader_id = '@Studio' WHERE id = '00000000003';
            """)
        self.send("/exclusions", {"kind": "video", "target": "00000000002"})
        for headers in (self.owner, self.member()):
            expected = self.get("/watch/00000000000", headers).json["related"]
            page = self.pages("/videos/00000000000/related", 25, headers)
            self.assertEqual([v["id"] for v in page], [v["id"] for v in expected])
            self.assertEqual(page[0]["title"], "Dog 209")
            legacy = next(v for v in page if v["id"] == "00000000003")
            self.assertEqual(legacy["channel"]["id"], "channel")

    def test_search_prioritizes_exact_id_and_first_matching_suggestion(self):
        with self.app.app_context(), database() as db:
            db.executescript("""
                INSERT INTO videos(id, title, original) VALUES
                    ('11111111111', 'Local result', 'one.webm'), ('22222222222', 'Second', 'two.webm');
                INSERT INTO seed_channels(id, name) VALUES ('channel', '33333333333');
                INSERT INTO seed_videos(id, channel_id, title, tags) VALUES
                    ('44444444444', 'channel', '33333333333 title', '[]'),
                    ('33333333333', 'channel', 'Exact ID', '[]'),
                    ('55555555555', 'channel', 'Creator match', '[]'),
                    ('66666666666', 'other', 'Unrelated', '[]');
                INSERT INTO related_videos(video_id, position, id, title) VALUES
                    ('11111111111', 0, '44444444444', '33333333333 repeated title'),
                    ('11111111111', 1, '55555555555', '33333333333 repeated creator'),
                    ('11111111111', 2, '66666666666', 'Unrelated suggestion'),
                    ('11111111111', 3, '66666666666', '33333333333 first'),
                    ('22222222222', 0, '66666666666', '33333333333 later');
            """)
        for indexed in {self.app.extensions["seed_fts"], False}:
            with self.subTest(indexed=indexed), patch.dict(self.app.extensions, seed_fts=indexed):
                items = self.pages("/search?q=33333333333", 1)
                self.assertEqual([v["title"] for v in items], [
                    "Exact ID", "33333333333 title", "Creator match", "33333333333 first"
                ])

    def test_channel_paging_keeps_sources_together_and_respects_visibility(self):
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO channels(id, name) VALUES (?, ?)",
                           [("nv:2", "Studio"), ("nv:3", "Zulu"), ("nv:4", "studio"), ("nv:1", "Alpha")])
            db.execute("INSERT INTO channel_merges VALUES ('nv:1', 'nv:4', 'tabs')")
            db.execute("INSERT INTO videos(id, channel_id, original) VALUES ('nv:sm1', 'nv:1', 'x.webm')")
        pages = self.pages("/channels", 1)
        self.assertEqual([p["id"] for p in pages], ["nv:2", "nv:4", "nv:3"])
        self.assertEqual([s["id"] for s in pages[1]["sources"]], ["nv:4", "nv:1"])
        viewer = self.member()
        self.assertEqual(self.pages("/channels", 1, viewer), [pages[1]])
        self.assertEqual(self.get("/channels/nv:1", viewer).json["id"], "nv:4")
        self.assertEqual(self.get("/channels/nv:2", viewer).status_code, 404)

    def test_playlist_pages_match_editor_including_ties_and_repeated_entries(self):
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO playlists(id, title, source) VALUES (?, 'List', 'yt')",
                           [("yt1",), ("yt2",), ("yt3",)])
            db.executemany("INSERT INTO videos(id, original, timestamp, view_count) VALUES (?, ?, ?, ?)",
                           [("nv:sm1", "a", 10, 8), ("nv:sm2", None, 10, 3), ("nv:sm3", "b", None, None)])
            db.executemany("INSERT INTO playlist_items(playlist_id, video_id, position) VALUES ('yt2', ?, ?)",
                           [(f"nv:sm{i}", pos) for pos, i in enumerate([3, 1, 2, 1])])
            db.execute("INSERT INTO playlist_items(playlist_id, video_id, position) VALUES ('yt3', 'nv:sm2', 0)")
        viewer = self.member()
        self.assertEqual([p["id"] for p in self.pages("/playlists", 1, viewer)], ["yt2"])
        self.assertEqual(self.get("/playlists/yt3", viewer).status_code, 404)
        self.assertEqual(self.get("/playlists/yt2?offset=50", viewer).json["total"], 3)
        for mode in ("source", "custom", "latest", "oldest", "popular"):
            with self.app.app_context(), database() as db:
                db.execute("INSERT OR REPLACE INTO playlist_orders VALUES ('yt2', 0, ?, ?)",
                           (mode, json.dumps([4, 1, 3])))
            for headers in (self.owner, viewer):
                with self.subTest(mode=mode, owner=headers == self.owner):
                    snapshot = self.get("/playlists/yt2/snapshot", headers).json
                    items = self.pages("/playlists/yt2", 2, headers)
                    self.assertEqual([i["entry_id"] for i in items], snapshot["playback_order"])
                    self.assertEqual([i["entry_id"] for i in self.pages("/playlists/yt2?order=source", 2, headers)],
                                     [i["entry_id"] for i in snapshot["items"]])

    def test_upgrade_indexes_preexisting_imports_once(self):
        from backend.youniverse import init_youniverse

        if not self.app.extensions["seed_fts"]:
            self.skipTest("SQLite lacks FTS5")
        with self.app.app_context(), database() as db:
            db.execute("DROP TRIGGER index_seed_v2")
            db.execute("INSERT INTO seed_videos(id,title,channel_id,tags) VALUES ('11111111111','Sparrow','a','[]')")
        with patch.dict(self.app.extensions, seed_fts=False):
            self.assertEqual(len(self.pages("/search?q=Sparrow")), 1)
        init_youniverse(self.app)
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO seed_videos(id,title,channel_id,tags) VALUES ('22222222222','Sparrow','b','[]')")
        init_youniverse(self.app)
        self.assertEqual([item["id"] for item in self.pages("/search?q=Sparrow")], ["11111111111", "22222222222"])

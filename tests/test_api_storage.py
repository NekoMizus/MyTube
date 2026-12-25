import errno
import json
from pathlib import Path
from unittest.mock import patch

from api_support import CHANNEL, SessionTest
from backend.accounts import database
from backend.app import create_api_app
from backend.duplicates import merge_videos
from backend.library import index_download, read_comments, sync_library
from backend.storage import video_folder


class StorageAssignmentTest(SessionTest):
    video = "/admin/storage/video/11111111111"

    def setUp(self):
        super().setUp()
        self.archive = self.root.parent / "art"
        self.archive.mkdir()
        self.location = self.send("/admin/storage", {"label": "Art", "path": str(self.archive)}).json["id"]
        self.folder = self.root / "yt11111111111"
        self.folder.mkdir()
        (self.folder / "yt11111111111.mp4").write_bytes(b"media")
        (self.folder / "yt11111111111.info.json").write_text('{"title":"Still life"}')
        with self.app.app_context():
            sync_library(force=True)

    def assign(self, path, location=1):
        worker = self.app.extensions["downloads"]
        with patch.object(worker, "start"):
            response = self.send(path, {"id": location})
            self.assertEqual(response.status_code, 202, response.text)
        worker.drain()
        return self.remote.get(response.location, headers=self.owner).json

    def test_move_whole_folder_and_return_to_default(self):
        options = self.get(self.video).json
        self.assertEqual(options["current"], 0)
        self.assertEqual(options["locations"], [{"id": self.location, "label": "Art"}])
        for location, root in [(self.location, self.archive), (self.location, self.archive), (0, self.root)]:
            job = self.assign(self.video, location)
            self.assertEqual(job["state"], "done")
            self.assertEqual(job["result"]["processed"], 1)
            self.assertEqual(self.get(self.video).json["current"], location)
            with self.app.app_context():
                sync_library(force=True)
                self.assertEqual(video_folder("11111111111"), root / self.folder.name)
            self.assertTrue((root / self.folder.name / "yt11111111111.info.json").exists())
            self.assertEqual(self.folder.exists(), location == 0)
            self.assertEqual((self.archive / self.folder.name).exists(), location != 0)
            with self.get("/media/11111111111/yt11111111111.mp4") as media:
                self.assertEqual(media.data, b"media")

    def test_unlabeled_downloads_follow_actual_storage_for_admins(self):
        def cards(headers=None):
            return {item["id"]: item for item in self.get("/home?feed=downloads", headers).json["videos"]}

        # A new rule doesn't move the existing video. A listing alone isn't a download.
        self.send("/admin/storage/rules", {"id": self.location, "purpose": "yt"}, "PUT")
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO videos (id, list_position) VALUES ('22222222222', 1)")
        items = cards()
        self.assertIs(items["11111111111"]["unlabeled"], True)
        self.assertNotIn("unlabeled", items["22222222222"])
        self.assertNotIn("unlabeled", cards(self.member())["11111111111"])
        self.assertNotIn("unlabeled", self.get("/home").json["videos"][0])
        self.assign(self.video, self.location)
        self.assertIs(cards()["11111111111"]["unlabeled"], False)
        self.assign(self.video, 0)
        self.assertIs(cards()["11111111111"]["unlabeled"], True)

    def test_channel_and_playlist_cover_distinct_videos_and_future_downloads(self):
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO channels(id, name) VALUES (?, 'Artist'), ('nv:42', 'Studio')", (CHANNEL,))
            db.execute("INSERT INTO channel_merges VALUES ('nv:42', ?, 'tabs')", (CHANNEL,))
            db.execute("UPDATE videos SET channel_id = ?", (CHANNEL,))
            db.execute("INSERT INTO videos(id, channel_id) VALUES ('nv:sm9', 'nv:42'), ('22222222222', NULL)")
            db.execute("INSERT INTO playlists(id, source, title) VALUES ('ytPL1', 'yt', 'Drawing')")
            db.executemany("INSERT INTO playlist_items(playlist_id, video_id, position) VALUES ('ytPL1', ?, ?)",
                           [('nv:sm9', 0), ('22222222222', 1), ('nv:sm9', 2)])
        channel = "/admin/storage/channel/" + CHANNEL
        self.assertEqual(self.get(channel).json["total"], 2)
        self.assertEqual(self.assign(channel)["result"]["processed"], 2)
        self.assertEqual(self.get(channel).json["current"], self.location)
        with self.app.app_context():
            self.assertEqual(video_folder("nv:sm9").parent, self.archive)
            self.assertEqual(video_folder("22222222222").parent, self.root)
        self.send("/admin/storage/rules", {"id": self.location, "purpose": "yt"}, "PUT")
        self.assertEqual(self.assign("/admin/storage/playlist/ytPL1", 0)["result"]["processed"], 2)
        with self.app.app_context():
            self.assertEqual(video_folder("nv:sm9").parent, self.root)
            self.assertEqual(video_folder("22222222222", topic="Art").parent, self.root)
            self.assertEqual(video_folder("11111111111").parent, self.archive)

    def test_selection_moves_only_chosen_videos_and_pins_future_downloads(self):
        path = "/admin/storage/selection"
        data = {"video_ids": ["11111111111", "nv:sm9", "nv:sm9"]}
        member = self.member()
        worker = self.app.extensions["downloads"]
        with patch.object(worker, "start") as start:
            self.assertEqual(self.send(path + "/options", data, headers=member).status_code, 403)
            self.assertEqual(self.send(path, dict(data, id=1), headers=member).status_code, 403)
            self.assertEqual(self.send(path, {"video_ids": ["nv:sm9", "bad"], "id": 1}).status_code, 400)
            self.assertEqual(self.send(path, dict(data, id=True)).status_code, 400)
            start.assert_not_called()
            options = self.send(path + "/options", data).json
            self.assertEqual(options["total"], 2)
            self.assertIsNone(options["current"])
            response = self.send(path, dict(data, id=self.location))
            self.assertEqual(response.status_code, 202)
        worker.drain()
        self.assertEqual(self.send(path + "/options", data).json["current"], self.location)
        self.assertEqual(self.get("/queue").json["items"][0]["target"], "2 selected videos")
        self.assertTrue((self.archive / self.folder.name).exists())
        with self.app.app_context():
            self.assertEqual(video_folder("nv:sm9").parent, self.archive)
            self.assertEqual(video_folder("22222222222").parent, self.root)

    def test_search_result_pin_survives_import_and_overrides_rules(self):
        path = "/admin/storage/video/nv:sm9"
        self.assertIsNone(self.get(path).json["current"])
        self.assertEqual(self.assign(path)["state"], "done")
        self.assertEqual(self.send("/admin/storage/1", method="DELETE").status_code, 400)
        with self.app.app_context():
            folder = video_folder("nv:sm9", topic="Other")
            self.assertEqual(folder, self.archive / "nvsm9")
            self.assertFalse(folder.exists())
            folder.mkdir()
            (folder / "nvsm9.mp4").write_bytes(b"media")
            sync_library(force=True)
            self.assertFalse(database().execute("SELECT * FROM pending_storage").fetchall())
        self.assertEqual(self.get("/admin/storage").json["locations"][0]["total"], 1)
        self.assertEqual(self.assign(path, 0)["state"], "done")
        self.assertEqual(self.send("/admin/storage/1", method="DELETE").status_code, 204)

    def test_merged_assignment_can_be_released_without_moving_kept_files(self):
        other = "22222222222"
        path = "/admin/storage/video/" + other
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO videos(id, title, list_position) VALUES (?, 'Other', 0)", (other,))
        self.assertEqual(self.assign(path)["state"], "done")
        report = self.send("/duplicates", {"kind": "video", "first_id": "11111111111", "second_id": other})
        self.assertTrue(report.json["reported"])
        merge = self.send("/admin/duplicates/video/1", {"decision": "merge", "keep": "11111111111"})
        self.assertEqual(merge.status_code, 200)
        self.assertEqual(self.get(path).json["current"], 0)
        self.assertEqual(self.assign(path, 0)["state"], "done")
        self.assertEqual(self.send("/admin/storage/1", method="DELETE").status_code, 204)
        self.assertEqual((self.folder / "yt11111111111.mp4").read_bytes(), b"media")

    def test_chained_merges_inherit_pending_storage_unless_already_assigned(self):
        first, second, third = "22222222222", "33333333333", "44444444444"
        self.assign("/admin/storage/video/" + first)
        self.assign("/admin/storage/video/" + third, 0)
        with self.app.app_context(), database() as db:
            db.executemany("INSERT INTO videos(id) VALUES (?)", [(first,), (second,), (third,)])
            merge_videos(db, second, first)
            self.assertEqual(video_folder(second).parent, self.archive)
            merge_videos(db, third, second)
            self.assertEqual([tuple(row) for row in db.execute("SELECT * FROM pending_storage")], [(third, None)])
        self.assertEqual(self.get("/admin/storage/video/" + first).json["current"], 0)

    def test_startup_repairs_old_pending_assignments_idempotently(self):
        with self.app.app_context(), database() as db:
            db.executescript("""
                INSERT INTO videos(id) VALUES ('22222222222'), ('33333333333'), ('44444444444');
                INSERT INTO video_merges VALUES ('22222222222', '11111111111'), ('33333333333', '44444444444');
                INSERT INTO pending_storage VALUES ('22222222222', 1), ('33333333333', 1), ('nv:sm9', NULL);
            """)
        for _ in range(2):
            with create_api_app(self.app.config).app_context():
                self.assertEqual(dict(database().execute("SELECT * FROM pending_storage")),
                                 {"44444444444": self.location, "nv:sm9": None})
                self.assertEqual(video_folder("11111111111"), self.folder)
                self.assertEqual(video_folder("44444444444").parent, self.archive)
                self.assertFalse(database().execute("PRAGMA foreign_key_check").fetchall())

    def test_channel_continues_past_conflict_and_retries_only_unfinished_videos(self):
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO channels(id, name) VALUES (?, 'Art')", (CHANNEL,))
            db.execute("UPDATE videos SET channel_id = ?", (CHANNEL,))
            db.executemany("INSERT INTO videos(id, channel_id, list_position) VALUES (?, ?, ?)",
                           [(f"{n:011}", CHANNEL, n) for n in range(150)])
        path = "/admin/storage/channel/" + CHANNEL
        link = self.archive / self.folder.name
        link.symlink_to(self.folder, target_is_directory=True)
        job = self.assign(path)
        self.assertEqual(job["state"], "failed")
        self.assertIn("11111111111", job["error"]["message"])
        self.assertTrue(link.is_symlink())
        self.assertTrue(self.folder.exists())
        self.assertEqual(self.get("/admin/storage").json["locations"][0]["total"], 150)
        link.unlink()
        self.assertEqual(self.assign(path)["result"]["processed"], 151)
        self.assertEqual(self.get(path).json["current"], self.location)

    def test_cross_device_copy_failure_and_retry(self):
        rename = Path.rename

        def cross_device(folder, target):
            if folder == self.folder:
                raise OSError(errno.EXDEV, "Separate devices")
            return rename(folder, target)

        with patch.object(Path, "rename", cross_device):
            with patch("backend.relocation.shutil.copytree", side_effect=OSError("Full disk")):
                self.assertEqual(self.assign(self.video)["state"], "failed")
                self.assertEqual(list(self.archive.iterdir()), [])
                self.assertEqual(self.get(self.video).json["current"], 0)
            self.assertEqual(self.assign(self.video)["state"], "done")
        self.assertFalse(self.folder.exists())
        self.assertEqual((self.archive / self.folder.name / "yt11111111111.mp4").read_bytes(), b"media")

    def test_offline_source_cannot_be_reassigned_as_a_new_download(self):
        self.assertEqual(self.assign(self.video)["state"], "done")
        self.archive.rename(self.archive.with_name("offline"))
        self.assertEqual(self.assign(self.video, 0)["state"], "failed")
        self.assertEqual(self.get(self.video).json["current"], self.location)
        self.assertFalse(self.folder.exists())

    def test_reconnect_restores_playback_and_preserves_merged_comments(self):
        key = "11111111111"
        self.assertEqual(self.assign(self.video)["state"], "done")
        folder = self.archive / self.folder.name
        comments = folder / (folder.name + ".comments.json")
        with self.app.app_context():
            for label in ("first", "second"):
                rows = [{"id": label, "text": label}]
                comments.write_text(json.dumps(rows))
                index_download(folder, comment_update=rows)
            saved = read_comments(key)
            self.assertEqual(len(saved), 2)
            offline = self.archive.rename(self.archive.with_name("offline"))
            sync_library()
            self.assertFalse(database().execute("SELECT 1 FROM video_files WHERE video_id = ?", (key,)).fetchone())
        self.assertFalse(self.get("/videos/" + key).json["downloaded"])

        restarted = create_api_app(self.app.config)
        offline.rename(self.archive)
        with restarted.app_context():
            sync_library()
            self.assertEqual(read_comments(key), saved)
        self.assertTrue(self.get("/videos/" + key).json["downloaded"])
        with self.app.app_context():
            for rows in ([{"id": "manual", "text": "Replacement"}], []):
                comments.write_text(json.dumps(rows))
                sync_library(force=True)
                self.assertEqual(read_comments(key), rows)

    def test_destination_conflict_and_offline_drive_preserve_source(self):
        target = self.archive / self.folder.name
        target.mkdir()
        (target / "keep").write_bytes(b"untouched")
        self.assertEqual(self.assign(self.video)["state"], "failed")
        self.assertEqual((target / "keep").read_bytes(), b"untouched")
        self.archive.rename(self.archive.with_name("offline"))
        self.assertEqual(self.assign(self.video)["state"], "failed")
        self.assertFalse(self.archive.exists())
        self.assertEqual((self.folder / "yt11111111111.mp4").read_bytes(), b"media")
        self.assertEqual(self.get(self.video).json["current"], 0)

    def test_reject_invalid_destinations_and_non_admin_access(self):
        member = self.member()
        app = self.token(["downloads:write"])
        with patch.object(self.app.extensions["downloads"], "start") as start:
            for headers in (member, app):
                self.assertEqual(self.get(self.video, headers).status_code, 403)
                self.assertEqual(self.send(self.video, {"id": 1}, headers=headers).status_code, 403)
            for key in (-1, True, "1", 500, None, 2**64):
                self.assertEqual(self.send(self.video, {"id": key}).status_code, 400)
            for target in ("channel/missing", "playlist/missing", "video/bad", "path/other"):
                self.assertEqual(self.send("/admin/storage/" + target, {"id": 1}).status_code, 404)
            start.assert_not_called()
        job = self.assign(self.video)
        self.assertEqual(self.get("/jobs/" + str(job["id"]), app).status_code, 404)

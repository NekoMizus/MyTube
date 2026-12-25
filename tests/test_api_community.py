import json

from backend.accounts import database
from backend.channels import save_uploads
from backend.library import sync_library
from api_support import CHANNEL, SessionTest, entry

VIDEO = "11111111111"
OTHER = "22222222222"


class CommunityTest(SessionTest):
    def setUp(self):
        super().setUp()
        self.viewer = self.member()
        for key in (VIDEO, OTHER):
            folder = self.root / ("yt" + key)
            folder.mkdir()
            base = folder / folder.name
            base.with_suffix(".webm").write_bytes(b"video")
            base.with_suffix(".info.json").write_text(json.dumps({
                "title": key, "channel_id": CHANNEL, "channel": "Studio", "duration": 12}))
        with self.app.app_context():
            sync_library()

    def test_clip_lifecycle_and_permissions(self):
        data = dict(video_id=VIDEO, name="Test", start_ms=0, end_ms=200)
        for value in (True, 1.5, "100", -1, 99, 13000):
            self.assertEqual(self.send("/clips", dict(data, end_ms=value)).status_code, 400)
        response = self.send("/clips", data)
        self.assertEqual(response.status_code, 201)
        clip = response.json
        path = "/clips/" + clip["id"]
        self.assertEqual(self.get("/clips?limit=1").json["items"][0]["video_id"], VIDEO)
        self.assertEqual(self.get("/me/export").json["clips"][0]["id"], clip["id"])
        self.assertEqual(self.get(path, self.viewer).json, clip)
        self.assertEqual(self.get("/clips", self.viewer).json["items"], [])
        self.assertEqual(self.send(path, method="DELETE", headers=self.viewer).status_code, 404)
        watch = self.get("/watch/" + VIDEO + "?clip=" + clip["id"], self.viewer).json
        self.assertEqual(watch["clip"]["end_ms"], 200)
        self.assertEqual(self.send(path, method="DELETE").status_code, 204)
        self.assertEqual(self.get(path, self.viewer).status_code, 404)

    def test_bells_preview_and_read(self):
        path = "/channels/" + CHANNEL + "/notifications"
        with self.app.app_context(), database() as db:
            db.execute("UPDATE channels SET videos_updated=CURRENT_TIMESTAMP WHERE id=?", (CHANNEL,))
            save_uploads(db, CHANNEL, {VIDEO: entry()})
        self.assertEqual(self.send(path, {"enabled": 1}, "PUT").status_code, 400)
        self.assertEqual(self.send(path, {"enabled": True}, "PUT").json["channels"], [CHANNEL])
        self.assertEqual(self.get("/me/export").json["channel_bells"][0]["channel_id"], CHANNEL)
        with self.app.app_context(), database() as db:
            save_uploads(db, CHANNEL, {OTHER: entry(OTHER), VIDEO: entry()})
        self.assertEqual(self.get("/notifications").json["unread"], 1)
        self.assertEqual(self.get("/notifications/inbox").json["videos"][0]["id"], OTHER)
        self.assertEqual(self.get("/notifications").json["unread"], 1)
        self.assertEqual(self.get("/notifications", self.viewer).json["unread"], 0)
        self.assertTrue(self.send("/notifications/read").json["videos"][0]["unread"])
        self.assertEqual(self.get("/notifications").json["unread"], 0)
        self.assertEqual(self.send(path, {"enabled": False}, "PUT").json["channels"], [])

    def test_two_report_types_and_review(self):
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO channels (id, name) VALUES ('nv:42', 'Another')")
        for kind, first, second, decision in (("channel", CHANNEL, "nv:42", "tabs"),
                                             ("video", VIDEO, OTHER, "merge")):
            report = {"kind": kind, "first_id": first, "second_id": second}
            self.assertTrue(self.send("/duplicates", report).json["reported"])
            self.assertFalse(self.send("/duplicates", report).json["reported"])
            path = "/admin/duplicates"
            self.assertEqual(self.get(path, self.viewer).status_code, 403)
            item, = self.get(path).json["items"]
            self.assertEqual(len(item["pages"]), 2)
            review = f"{path}/{kind}/{item['id']}"
            choice = {"decision": decision, "keep": first}
            self.assertEqual(self.send(review, choice, headers=self.viewer).status_code, 403)
            self.assertEqual(self.send(review, choice).status_code, 200)
            self.assertEqual(self.get(path).json["items"], [])
        self.assertEqual(self.get("/home?channel=nv:42").json["channel"], CHANNEL)
        self.assertEqual(self.get("/watch/" + OTHER).json["video"]["id"], VIDEO)

    def test_app_tokens_do_not_grant_private_or_admin_access(self):
        app = self.token()
        for path in ("/clips", "/notifications", "/notifications/inbox", "/admin/duplicates"):
            self.assertEqual(self.get(path, app).status_code, 403)
        for path in ("/duplicates", "/notifications/read", "/clips", "/admin/duplicates/video/1"):
            self.assertEqual(self.send(path, {}, headers=app).status_code, 403)

    def test_playback_refreshes_existing_folder_before_visibility_check(self):
        path = f"/videos/{VIDEO}/playback"
        media = self.root / ("yt" + VIDEO) / ("yt" + VIDEO + ".webm")
        self.assertTrue(self.get(path, self.viewer).json["downloaded"])
        offline = media.rename(media.with_suffix(".offline"))
        self.assertEqual(self.get(path, self.viewer).status_code, 404)
        self.assertEqual(self.get(path).json["sources"], [])
        offline.rename(media)
        source, = self.get(path, self.viewer).json["sources"]
        with self.remote.get(source["url"]) as response:
            self.assertEqual(response.data, b"video")

    def test_merge_extends_bell_and_preserves_unread(self):
        path = f"/channels/{CHANNEL}/notifications"
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO channels(id,name) VALUES ('nv:42','Nico')")
            save_uploads(db, CHANNEL, {VIDEO: entry()})
            save_uploads(db, "nv:42", {"nv:sm1": {"title": "Old"}})
        self.send(path, {"enabled": True}, "PUT")
        with self.app.app_context(), database() as db:
            save_uploads(db, CHANNEL, {OTHER: entry(OTHER), VIDEO: entry()})
        self.send("/duplicates", dict(kind="channel", first_id=CHANNEL, second_id="nv:42"))
        self.assertEqual(self.send("/admin/duplicates/channel/1", dict(decision="tabs", keep="nv:42")).status_code, 200)
        self.assertEqual(self.get("/notifications").json["unread"], 1)
        with self.app.app_context(), database() as db:
            save_uploads(db, "nv:42", {"nv:sm2": {"title": "New"}, "nv:sm1": {"title": "Old"}})
        self.assertEqual(self.get("/notifications").json["unread"], 2)
        self.assertEqual(self.get("/notifications", self.viewer).json["channels"], [])
        self.assertEqual(self.send(path, {"enabled": False}, "PUT").json["channels"], [])

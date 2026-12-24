import json
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from backend.accounts import database, transaction
from backend.channels import save_uploads
from backend.library import sync_library
from backend.playlists import replace_items
from backend.sources import folder_name
from support import PASSWORD, SignedInTest, post, signup
from test_channels import CHANNEL, page_data


YT = "Abc-d_12345"
NV = "nv:sm123"
THIRD = "22222222222"
QUEUE = "/settings/duplicates"


class DuplicateTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.video(YT, "Studio recording", view_count=35, related=[{"id": NV, "title": "Original"}])
        self.video(NV, "Original", view_count=0, tags=["Live"], description="Nico description",
                   comments=[{"id": "x", "text": "Nico comment"}], formats=[{"url": "private-url"}])
        self.client.get("/")
        post(self.client, "/settings/signups", signup="open", category=1)
        self.viewer = self.web.test_client()
        signup(self.viewer, "member", "open")

    def video(self, key, title, **details):
        base = self.root / folder_name(key) / folder_name(key)
        base.parent.mkdir(exist_ok=True)
        base.with_suffix(".webm").write_bytes(key.encode())
        base.with_suffix(".info.json").write_text(json.dumps({"title": title, "duration": 95, **details}))

    def report(self, first=YT, second=NV, client=None):
        return post(client or self.viewer, "/duplicates", video_id=first, other_id=second)

    def merge(self, keep, report=1):
        return post(self.client, f"{QUEUE}/{report}", decision="merge", keep=keep)

    def test_permissions_pair_validation_and_dismissal(self):
        self.assertEqual(self.viewer.get(QUEUE).status_code, 403)
        self.assertNotIn(QUEUE, self.viewer.get("/settings").text)
        self.assertEqual(self.viewer.post("/duplicates", data={"video_id": YT, "other_id": NV}).status_code, 403)
        for invalid in (YT, THIRD, "bogus", ""):
            self.assertEqual(self.report(second=invalid).status_code, 400)
        self.assertTrue(self.report().json["reported"])
        self.assertFalse(self.report(NV, YT, self.client).json["reported"])
        self.assertEqual(post(self.viewer, QUEUE + "/1", decision="merge", keep=NV).status_code, 403)
        self.assertEqual(self.merge(THIRD).status_code, 400)
        self.assertEqual(post(self.client, QUEUE + "/1", decision="other").status_code, 400)
        page = self.client.get(QUEUE).text
        self.assertIn("Reported by member", page)
        self.assertIn("Studio recording", page)
        self.assertIn("Original", page)
        self.assertEqual(page.count('name="keep"'), 2)
        post(self.client, QUEUE + "/1", decision="dismiss")
        self.assertFalse(self.report().json["reported"])
        self.merge(YT)  # stale review form
        self.assertIn("No pending reports", self.client.get(QUEUE).text)
        self.assertEqual(len(page_data(self.viewer.get("/"))["videos"]), 2)
        with self.app.app_context(), transaction() as db:
            db.execute("UPDATE users SET watch = 0 WHERE id = 2")
        self.assertEqual(self.report().status_code, 403)

    def test_old_links_and_metadata_survive_reindex(self):
        self.report()
        self.assertEqual(self.merge(YT).status_code, 302)
        for path in ("?v=nv:sm123", "?nv=sm123", "?v=sm123"):
            response = self.viewer.get("/watch" + path + "&t=42&play=1&from_search=1", follow_redirects=True)
            self.assertEqual(len(response.history), 1)
            self.assertEqual(parse_qs(urlsplit(response.history[0].location).query),
                             {"v": [YT], "t": ["42"], "play": ["1"], "from_search": ["1"]})
            self.assertIn('role="tablist"', response.text)
            self.assertNotIn("private-url", response.text)
            self.assertNotIn("Nico comment", response.text)
            data = page_data(response, "watch")
            self.assertEqual(data["video"]["title"], "Studio recording")
            self.assertEqual(data["video"]["view_count"], 35)
            self.assertEqual(data["related"], [])
            other, = data["alternates"]
            self.assertEqual(other["id"], NV)
            self.assertEqual(other["description"], "Nico description")
            self.assertEqual(other["view_count"], 0)
            self.assertEqual(other["tags"], ["Live"])
            self.assertIn(YT, data["sources"][0]["url"])
        for query in ("original", "sm123", "studio"):
            results = page_data(self.viewer.get("/?q=" + query))
            self.assertEqual([v["id"] for v in results["videos"]], [YT])
        self.video(NV, "Refreshed title")
        with self.app.app_context():
            sync_library(force=True)
        result = self.client.get("/watch?nv=sm123", headers={"Accept": "application/json"}, follow_redirects=True)
        self.assertEqual(result.json["alternates"][0]["title"], "Refreshed title")
        self.assertEqual([v["id"] for v in page_data(self.client.get("/"))["videos"]], [YT])
        self.assertEqual([v["id"] for v in self.client.get("/library/choices").json["videos"]], [YT])
        self.assertEqual(self.report().status_code, 400)

    def test_playlist_preserves_repeats_and_selection_across_refresh(self):
        def refresh():
            with self.app.app_context(), transaction() as db:
                db.execute("INSERT OR IGNORE INTO playlists (id, source, title) VALUES ('ytXYZ', 'yt', 'Mix')")
                replace_items(db, "ytXYZ", [(YT, {"title": "Listing"})] * 2)

        refresh()
        old = page_data(self.client.get("/playlist?yt=XYZ"), "playlist")["videos"]
        self.report()
        self.merge(NV)
        refresh()
        data = page_data(self.viewer.get(old[1]["url"], follow_redirects=True), "watch")
        self.assertEqual(data["video"]["id"], NV)
        self.assertEqual(data["playlist"]["index"], 1)
        items = data["playlist"]["items"]
        self.assertEqual([v["id"] for v in items], [NV, NV])
        self.assertEqual([v["entry_id"] for v in items], [v["entry_id"] for v in old])
        self.assertEqual(page_data(self.viewer.get("/watch"), "watch")["video"]["id"], NV)
        with patch("backend.search.youtube_search", return_value=[{"id": YT}]):
            self.assertEqual(post(self.client, "/search/youtube", q="studio").json["videos"][0]["id"], NV)

    def test_overlapping_reports_and_chained_merge(self):
        self.video(THIRD, "Another copy")
        self.viewer.get("/")
        self.report()
        self.report(NV, THIRD)
        self.merge(YT)
        self.merge(THIRD, 2)
        self.assertIn("Report #3", self.client.get(QUEUE).text)
        self.merge(THIRD, 3)
        for key in (YT, NV):
            response = self.viewer.get("/watch?v=" + key, follow_redirects=True)
            self.assertEqual(len(response.history), 1)
            data = page_data(response, "watch")
            self.assertEqual(data["video"]["id"], THIRD)
            self.assertEqual({v["id"] for v in data["alternates"]}, {YT, NV})
        with self.app.app_context():
            self.assertEqual(database().execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_listing_visibility_and_channel_cleanup(self):
        with self.app.app_context(), transaction() as db:
            db.execute("INSERT INTO channels (id, name) VALUES (?, 'Studio')", (CHANNEL,))
            save_uploads(db, CHANNEL, {THIRD: {"title": "Listing"}})
            db.execute("INSERT INTO thumbnails VALUES (?, 'image/jpeg', ?)", (THIRD, b"thumbnail"))
        self.assertEqual(self.report(NV, THIRD).status_code, 400)
        self.assertTrue(self.report(NV, THIRD, self.client).json["reported"])
        self.merge(THIRD)
        self.assertIn("Download the page", self.client.get(QUEUE).text)
        self.merge(NV)
        with self.app.app_context(), transaction() as db:
            save_uploads(db, CHANNEL, {})
        data = page_data(self.viewer.get("/watch?v=" + THIRD, follow_redirects=True), "watch")
        self.assertEqual(data["video"]["id"], NV)
        self.assertEqual(data["alternates"][0]["title"], "Listing")
        self.assertEqual(self.client.get("/thumbnails/" + THIRD).data, b"thumbnail")

    def test_pending_reports_are_paged_and_survive_account_removal(self):
        self.video(THIRD, "Third")
        self.report()
        self.report(NV, THIRD)
        deleted = post(self.viewer, "/settings/delete", current=PASSWORD, confirm="delete", timing="now")
        self.assertEqual(deleted.location, "/login")
        with patch("website.routes.admin.REPORTS_PER_PAGE", 1):
            first = self.client.get(QUEUE).text
            self.assertIn("a former user", first)
            self.assertIn("Next reports", first)
            self.assertNotIn("Third", first)
            second = self.client.get(QUEUE + "?page=2").text
            self.assertIn("Third", second)
            self.assertIn("Previous reports", second)
            self.assertNotIn("Next reports", second)
        self.merge(NV)
        self.assertIn("Third", self.client.get(QUEUE).text)

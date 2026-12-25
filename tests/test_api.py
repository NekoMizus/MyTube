import json
import re
from unittest.mock import patch

from backend.accounts import PERMISSIONS, database, digest
from backend.jobs import claim
from api_support import CHANNEL, PASSWORD, ROOT, SessionTest, entry

VIDEO = "Abc-d_12345"
PATH = "/videos/" + VIDEO


class ApiTest(SessionTest):
    def setUp(self):
        super().setUp()
        self.headers = self.token()

    def permissions(self, *enabled):
        data = {"name": "Members", "permissions": {key: key in enabled for key in PERMISSIONS}}
        self.assertEqual(self.send("/admin/categories/1", data, "PUT", self.owner).status_code, 204)

    def downloader(self):
        self.permissions("watch", "comments", "download")
        return self.member()

    def local(self):
        folder = self.root / ("yt" + VIDEO)
        folder.mkdir()
        base = folder / folder.name
        base.with_suffix(".webm").write_bytes(b"0123456789")
        base.with_suffix(".info.json").write_text(json.dumps({
            "title": "Demo", "channel_id": CHANNEL, "channel": "Example", "view_count": 20,
            "height": 720, "chapters": [{"title": "Intro", "start_time": 0}],
            "formats": [{"url": "private"}], "description": "A test",
        }))
        base.with_suffix(".comments.json").write_text(json.dumps([
            {"id": "1", "text": "hello"}, {"id": "2", "text": "reply", "parent": "1"}]))
        base.with_suffix(".en.vtt").write_text("WEBVTT\n")
        base.with_suffix(".dub.de.m4a").write_bytes(b"audio")
        base.with_suffix(".jpg").write_bytes(b"image")
        self.assertEqual(self.get(PATH).status_code, 200)

    def test_openapi_covers_routes_and_json_errors_are_isolated(self):
        spec = self.remote.get(ROOT + "/openapi.json").json
        self.assertEqual(spec["servers"], [{"url": ROOT}])
        self.assertEqual(self.remote.get(ROOT + "/info").json["api_version"], "v1")
        expected = set()
        for rule in self.app.url_map.iter_rules():
            if not rule.rule.startswith(ROOT) or rule.endpoint == "api.specification":
                continue
            path = re.sub(r"<(?:int:)?(\w+)>", r"{\1}", rule.rule[len(ROOT):])
            for method in rule.methods - {"OPTIONS"}:
                if method != "HEAD" or rule.endpoint == "api.media":
                    expected.add((path, method.lower()))
        self.assertEqual(expected, {(path, method) for path, ops in spec["paths"].items() for method in ops})
        self.assertEqual(self.get("/bad").json["error"]["code"], "not_found")
        response = self.send("/videos", {})
        self.assertEqual(response.status_code, 405)
        self.assertIn("GET", response.headers["Allow"])
        self.assertTrue(response.is_json)

    def test_tokens_are_hashed_scoped_and_expire(self):
        token = self.headers["Authorization"].split()[1]
        with self.app.app_context():
            row = database().execute("SELECT * FROM api_tokens").fetchone()
            self.assertEqual(row["digest"], digest(token))
            self.assertEqual(row["scopes"], "library:read")
        self.assertNotIn(token, self.get("/me/tokens", self.owner).text)
        self.assertNotIn(token, self.get("/me/export", self.owner).text)
        for headers in ({}, {"Authorization": "Bearer bad"}):
            response = self.remote.get(ROOT + "/me", headers=headers)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        self.assertEqual(self.get("/me").json["scopes"], ["library:read"])
        for path in ("/downloads", "/playlists", "/search/youtube"):
            self.assertEqual(self.send(path, {}).status_code, 403)
        self.assertEqual(self.get("/jobs").status_code, 403)
        with self.app.app_context(), database() as db:
            db.execute("UPDATE api_tokens SET expires = CURRENT_TIMESTAMP")
        self.assertEqual(self.get("/me").status_code, 401)

    def test_member_permissions_password_and_deletion(self):
        member = self.member()
        self.assertEqual(self.send("/me/tokens/1", method="DELETE", headers=member).status_code, 404)
        request = {"name": "bad", "scopes": ["downloads:write"]}
        self.assertEqual(self.send("/me/tokens", request, headers=member).status_code, 403)
        self.headers = self.token(["comments:read"], member)
        self.assertEqual(self.get("/me").json["username"], "member")
        self.permissions("watch")
        self.assertEqual(self.get("/me").json["scopes"], ["library:read"])
        self.permissions()
        self.assertEqual(self.get("/videos").status_code, 403)
        self.permissions("watch")
        new = "different password"
        change = {"current": PASSWORD, "password": new, "confirm": new}
        self.assertEqual(self.send("/me/password", change, "PUT", member).status_code, 204)
        self.assertEqual(self.get("/videos").status_code, 401)
        member = {"Authorization": "Bearer " + self.login("member", new).json["token"]}
        self.headers = self.token(headers=member)
        delete = {"days": 2, "confirm": "delete", "current": new}
        self.assertEqual(self.send("/me", delete, "DELETE", member).status_code, 200)
        self.assertEqual(self.get("/me").status_code, 401)

    def test_cors_is_opt_in_and_limited_to_api(self):
        site = "http://127.0.0.1:8000"
        path = ROOT + "/playlists"
        headers = {"Origin": site, "Access-Control-Request-Method": "POST",
                   "Access-Control-Request-Headers": "Authorization,Content-Type"}
        allowed = "Access-Control-Allow-Origin"
        self.assertNotIn(allowed, self.remote.options(path, headers=headers).headers)
        origins = {"origins": [site, "https://trusted.example"]}
        self.assertEqual(self.send("/admin/origins", origins, "PUT", self.member()).status_code, 403)
        self.assertEqual(self.send("/admin/origins", origins, "PUT", self.owner).status_code, 204)
        self.assertEqual(self.send("/admin/origins", {"origins": ["*"]}, "PUT", self.owner).status_code, 400)
        response = self.remote.options(path, headers=headers)
        self.assertEqual(response.headers[allowed], site)
        self.assertIn("Authorization", response.headers["Access-Control-Allow-Headers"])
        self.assertIn("If-None-Match", response.headers["Access-Control-Allow-Headers"])
        self.assertIn("ETag", response.headers["Access-Control-Expose-Headers"])
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)
        self.assertIn("Origin", response.vary)
        self.assertEqual(self.remote.get(path, headers=headers).headers[allowed], site)
        self.assertNotIn(allowed, self.remote.get("/", headers=headers).headers)
        self.assertNotIn(allowed, self.remote.get(path, headers={"Origin": site + ".example"}).headers)
        self.assertEqual(self.send("/admin/origins", {"origins": []}, "PUT", self.owner).status_code, 204)
        self.assertNotIn(allowed, self.remote.options(path, headers=headers).headers)

    def test_catalog_filters_permissions_and_merges(self):
        self.local()
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO videos (id,title,has_info,is_short) VALUES ('nv:sm9','Demo Nico',1,1)")
            db.execute("INSERT INTO videos (id,title,has_info) VALUES ('11111111111','Alias',1)")
            db.execute("INSERT INTO video_merges VALUES ('11111111111',?)", (VIDEO,))
        data = self.get("/videos?limit=1").json
        self.assertEqual(data["pagination"], {"limit": 1, "offset": 0, "more": True})
        self.assertEqual(data["items"][0]["id"], VIDEO)
        self.assertTrue(data["items"][0]["downloaded"])
        self.assertNotIn("url", data["items"][0])
        for path in ("/videos?limit=1&offset=1", "/videos?short=true", "/videos?provider=nico",
                     "/videos?downloaded=false", "/search?q=demo&limit=1&offset=1"):
            self.assertEqual([v["id"] for v in self.get(path).json["items"]], ["nv:sm9"])
        for query in ("limit=101", "limit=0", "offset=-1", "downloaded=no", "provider=unknown"):
            self.assertEqual(self.get("/videos?" + query).status_code, 400)
        self.assertEqual(self.get("/videos/11111111111").json["id"], VIDEO)
        self.assertEqual(self.get("/search?q=alias").json["items"][0]["id"], VIDEO)
        self.assertEqual(self.get(PATH).json["chapters"][0]["title"], "Intro")
        self.assertNotIn("private", self.get(PATH).text)
        self.assertEqual(self.get("/channels").json["items"][0]["id"], CHANNEL)
        self.assertEqual(self.get("/channels/" + CHANNEL).json["name"], "Example")
        self.assertEqual(self.get("/channels/" + CHANNEL + "/videos").json["items"][0]["id"], VIDEO)
        self.assertEqual(self.get(PATH + "/related").status_code, 200)
        self.assertEqual(self.get(PATH + "/history").json["items"][0]["view_count"], 20)
        self.headers = self.token(headers=self.member())
        self.assertEqual(len(self.get("/videos").json["items"]), 1)
        self.assertEqual(self.get("/videos/nv:sm9").status_code, 404)

    def test_resolve_device_lists_with_aliases_and_preview_links(self):
        self.local()
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO videos (id,title,has_info) VALUES ('11111111111','Alias',1), ('nv:sm9','Nico',1)")
            db.execute("INSERT INTO video_merges VALUES ('11111111111',?)", (VIDEO,))
        ids = [VIDEO, "11111111111", "22222222222", VIDEO, "nv:sm9"]
        path = "/library/resolve"
        with patch("backend.api.catalog.sync_library") as sync:
            response = self.send(path, {"ids": ids})
            sync.assert_called_once_with()
        self.assertEqual(response.status_code, 200)
        items = response.json["items"]
        self.assertEqual([row["requested_id"] for row in items], ids)
        self.assertEqual([row["video"] and row["video"]["id"] for row in items],
                         [VIDEO, VIDEO, None, VIDEO, "nv:sm9"])
        self.assertIsNone(items[-1]["video"]["preview_url"])
        link = items[0]["video"]["preview_url"]
        self.assertIn("/preview?ticket=", link)
        with self.remote.get(link, headers={"Range": "bytes=1-3"}) as preview:
            self.assertEqual(preview.status_code, 206)
            self.assertEqual(preview.data, b"123")
        self.assertEqual(self.remote.get(link.replace("/preview?", "/yt" + VIDEO + ".webm?")).status_code, 401)
        self.assertNotIn("private", response.text)
        self.headers = self.token(headers=self.member())
        result = self.send(path, {"ids": ids}).json["items"]
        self.assertIsNone(result[-1]["video"])
        self.assertIsNone(result[2]["video"])
        self.assertEqual(result[1]["video"]["id"], VIDEO)
        for invalid in ([], [True], [VIDEO, None], [VIDEO] * 101, ["../bad"], VIDEO, {}):
            self.assertEqual(self.send(path, {"ids": invalid}).status_code, 400)
        with self.app.app_context():
            self.assertFalse(database().execute("SELECT 1 FROM jobs").fetchone())
            self.assertFalse(database().execute("SELECT 1 FROM events WHERE detail LIKE ?", ("%" + VIDEO + "%",)).fetchone())

    def test_comments_chat_and_tickets(self):
        self.local()
        self.assertEqual(self.get(PATH + "/comments").status_code, 403)
        self.assertEqual(self.get(PATH + "/chat").status_code, 403)
        self.headers = self.token(["comments:read"], self.owner)
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO chat_replay VALUES (?,5,0,'hey')", (VIDEO,))
        self.assertEqual(self.get(PATH + "/comments?offset=1").json["items"][0]["parent"], "1")
        self.assertEqual(self.get(PATH + "/chat").json["items"], [{"time": 5, "text": "hey"}])
        self.assertFalse(self.get(PATH + "/chat?start=6").json["items"])
        data = self.get(PATH + "/playback").json
        self.assertEqual(data["audio"][0]["lang"], "de")
        self.assertEqual(data["tracks"][0]["lang"], "en")
        url = data["sources"][0]["url"]
        self.assertNotIn(self.headers["Authorization"].split()[1], url)
        bare = url.split("?")[0]
        self.assertEqual(self.remote.get(bare).status_code, 401)
        with self.remote.head(bare, headers=self.headers) as response:
            self.assertEqual(response.content_length, 10)
            etag = response.headers["ETag"]
        partial = {"Range": "bytes=2-4", "If-Range": etag}
        for method in ("GET", "HEAD"):
            with self.remote.open(url, method=method, headers=partial) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.headers["Content-Range"], "bytes 2-4/10")
                self.assertEqual(response.data, b"234" if method == "GET" else b"")
            with self.remote.open(url, method=method, headers={"If-None-Match": etag}) as response:
                self.assertEqual(response.status_code, 304)
                self.assertEqual(response.data, b"")
        with self.remote.get(url, headers={"Range": "bytes=2-4", "If-Range": '"previous"'}) as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, b"0123456789")
        with self.remote.get(url, headers={"Range": "bytes=-2"}) as response:
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.data, b"89")
        invalid = self.remote.get(url, headers={"Range": "bytes=11-12"})
        self.assertEqual(invalid.status_code, 416)
        self.assertEqual(invalid.headers["Content-Range"], "bytes */10")
        self.assertEqual(self.remote.get(url.replace(".webm", ".jpg")).status_code, 401)
        self.assertEqual(self.remote.get(bare.replace(".webm", ".info.json"), headers=self.headers).status_code, 404)
        with patch("backend.api.common.MEDIA_LIFETIME", -1):
            self.assertEqual(self.remote.get(url).status_code, 401)
        self.assertEqual(self.send("/me/tokens/2", method="DELETE", headers=self.owner).status_code, 204)
        self.assertEqual(self.remote.get(url).status_code, 401)

    def test_playlist_entries_scope_ownership_and_revision(self):
        self.local()
        self.headers = self.token(["playlists:write"], self.owner)
        result = self.send("/playlists", {"title": "Queue", "video_id": VIDEO})
        self.assertEqual(result.status_code, 201)
        path = result.location.removeprefix(ROOT)
        self.assertEqual(self.send(path, {"description": "test"}, "PATCH").status_code, 204)
        self.assertEqual(self.get("/playlists").json["items"][0]["title"], "Queue")
        added = self.send(path + "/items", {"video_id": VIDEO}).json["entry_id"]
        listing = self.get(path).json
        ids = [item["entry_id"] for item in listing["items"]]
        self.assertEqual(len(set(ids)), 2)
        order = {"scope": "shared", "mode": "custom", "revision": listing["revision"], "entries": ids[::-1]}
        self.assertEqual(self.send(path + "/order", order, "PUT").status_code, 204)
        self.assertEqual(self.send(path + "/order", order, "PUT").status_code, 409)
        self.assertEqual(self.get(path).json["items"][0]["entry_id"], added)
        owner = self.headers
        self.headers = self.token(["playlists:write"], self.member())
        self.assertEqual(self.send(path, {}, "DELETE").status_code, 403)
        self.headers = owner
        self.assertEqual(self.send(path + "/items/" + str(added), {}, "DELETE").status_code, 204)
        self.assertEqual(len(self.get(path).json["items"]), 1)
        self.assertEqual(self.send(path, {}, "DELETE").status_code, 204)
        self.assertEqual(self.get(path).status_code, 404)

    @patch("backend.search.youtube_search", return_value=[entry()])
    def test_search_and_download_reuse_provider_and_queue(self, search):
        self.headers = self.token(["search:remote", "downloads:write"], self.owner)
        result = self.send("/search/youtube", {"q": "cats"})
        self.assertEqual(result.json["items"][0]["provider"], "youtube")
        self.assertNotIn("private", result.text)
        search.assert_called_once_with("cats")
        search.side_effect = ValueError("private")
        self.assertEqual(self.send("/search/youtube", {"q": "cats"}).status_code, 502)
        self.assertEqual(self.send("/downloads", {"kind": "comments", "video_id": VIDEO}).status_code, 403)
        self.local()
        self.assertTrue(self.send("/downloads", {"kind": "video", "video_id": VIDEO}).json["cached"])
        self.assertEqual(self.send("/downloads", {"kind": "youniverse"}).status_code, 400)
        self.assertEqual(self.send("/downloads", {"kind": "subtitles", "video_id": VIDEO, "language": "all"}).status_code, 400)
        with patch.object(self.app.extensions["downloads"], "start"):
            self.headers = self.token(["downloads:write", "comments:read"], self.owner)
            for data in ({"kind": "channel", "channel": "@example"},
                         {"kind": "playlist", "playlist_id": "ytPL123"},
                         {"kind": "comments", "video_id": VIDEO},
                         {"kind": "dub", "language": "fr", "video_id": VIDEO},
                         {"kind": "metadata", "video_id": VIDEO},
                         {"kind": "video", "video_id": "nv:sm9"}):
                job = self.send("/downloads", data)
                self.assertEqual(job.status_code, 202, job.text)
                self.assertEqual(self.send("/downloads", data).location, job.location)
                self.assertEqual(self.remote.get(job.location, headers=self.headers).json["state"], "queued")
            self.assertEqual(len(self.get("/jobs").json["items"]), 6)
            self.headers = self.token(["downloads:write"], self.downloader())
            self.assertEqual(self.remote.get(job.location, headers=self.headers).status_code, 404)
            self.assertEqual(self.send("/downloads", data).location, job.location)
            self.assertEqual(len(self.get("/jobs").json["items"]), 1)

    def test_invalid_bodies_and_failed_playlist_edits_leave_no_state(self):
        self.headers = self.token(["playlists:write", "downloads:write"], self.owner)
        for data in ([], {"title": "x", "owner_id": 1}, {"title": "x", "video_id": "bad"},
                     {"title": "\ud800"}, {"title": "x", "view_count": False}):
            self.assertEqual(self.send("/playlists", data).status_code, 400)
        self.assertEqual(self.get("/playlists").json["items"], [])
        for kind, data in (("channel", {"channel": "https://example.org/"}),
                           ("video", {"video_id": "../invalid"}),
                           ("playlist", {"playlist_id": "ytPL1", "url": "private"})):
            self.assertEqual(self.send("/downloads", {"kind": kind, **data}).status_code, 400)
        for mime, status in (("text/plain", 415), ("application/json", 400)):
            response = self.remote.post(ROOT + "/downloads", headers=self.headers, content_type=mime, data="{")
            self.assertEqual(response.status_code, status)
            self.assertIn("error", response.json)
        self.assertEqual(self.get("/jobs").json["items"], [])

    def test_batch_downloads_skip_cached_join_active_and_resume_after_limits(self):
        self.local()
        path = "/downloads/batch"
        keys = [VIDEO, "nv:sm9", "nv:sm9", *[f"{i:011}" for i in range(5)]]
        data = {"video_ids": keys}
        self.assertEqual(self.send(path, data).status_code, 403)
        member = self.downloader()
        with patch.object(self.app.extensions["downloads"], "start") as start:
            for invalid in ([], [VIDEO, None], ["nv:sm9", "../"], keys * 32):
                self.assertEqual(self.send(path, {"video_ids": invalid}, headers=member).status_code, 400)
            start.assert_not_called()
            partial = self.send(path, data, headers=member).json
            self.assertEqual((partial["cached"], partial["joined"], partial["queued"]), (1, 1, 5))
            self.assertEqual(partial["retry_after"], 60)
            remaining = keys[partial["processed"]:]
            self.assertEqual(remaining, ["00000000004"])
            start.assert_called_once()
            with self.app.app_context(), database() as db:
                db.execute("UPDATE jobs SET state = 'done', result = '{}', status = 200")
                db.execute("INSERT INTO download_limits(user_id, daily) VALUES (2, 5)")
            result = self.send(path, {"video_ids": remaining}, headers=member).json
            self.assertEqual(result["processed"], 0)
            self.assertIn("limit reached", result["message"])
            self.assertNotIn("retry_after", result)
            result = self.send(path, {"video_ids": remaining}, headers=self.owner).json
            self.assertEqual(result, {"processed": 1, "queued": 1, "joined": 0, "cached": 0})

    def test_batch_checks_media_and_metadata_before_counting_cache_hits(self):
        self.local()
        self.headers = self.owner
        folder = self.root / ("yt" + VIDEO)
        media = folder / (folder.name + ".webm")
        path = "/downloads/batch"
        data = {"video_ids": [VIDEO, VIDEO]}
        with patch.object(self.app.extensions["downloads"], "start") as start:
            self.assertEqual(self.send(path, data).json["cached"], 2)
            start.assert_not_called()
            folder.rename(self.root.parent / "removed")
            self.assertEqual(self.send(path, data).json, {"processed": 2, "cached": 0, "queued": 1, "joined": 1})
            (self.root.parent / "removed").rename(folder)
            media.unlink()
            self.assertEqual(self.send(path, data).json["joined"], 2)
            media.write_bytes(b"restored")
            with self.app.app_context(), database() as db:
                db.execute("UPDATE videos SET has_info = 0 WHERE id = ?", (VIDEO,))
            self.assertEqual(self.send(path, data).json["joined"], 2)
            self.assertTrue(self.send("/downloads", {"kind": "video", "video_id": VIDEO}).json["joined"])

    def test_watch_batch_promotes_next_and_keeps_other_recommendations_in_the_background(self):
        self.headers = self.owner
        path = "/downloads/batch"
        first, other, upcoming, manual, last = [f"{i:011}" for i in range(5)]
        with patch.object(self.app.extensions["downloads"], "start"):
            self.assertEqual(self.send(path, {"video_ids": [last], "mode": "bad"}).status_code, 400)
            result = self.send(path, {"video_ids": [first, other, upcoming, manual], "mode": "up_next"})
            self.assertEqual(result.json["queued"], 4)
            result = self.send(path, {"video_ids": [upcoming, last], "mode": "up_next"})
            self.assertEqual(result.json["joined"], 1)
            self.assertTrue(self.send("/downloads", {"kind": "video", "video_id": manual}).json["joined"])
            self.send(path, {"video_ids": [upcoming], "mode": "background"})
        order = [first, upcoming, manual, other, last]
        self.assertEqual([row["target"] for row in self.get("/queue").json["items"]], order)
        with self.app.app_context(), database() as db:
            for key in order:
                row = claim(self.app.extensions["downloads"].lane)
                self.assertEqual(json.loads(row["payload"])["video_id"], key)
                with db:
                    db.execute("UPDATE jobs SET state = 'done' WHERE id = ?", (row["id"],))

    def test_selected_playlist_entries_keep_order_and_rollback_together(self):
        self.local()
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO videos(id, title) VALUES ('nv:sm9', 'Second')")
        data = {"video_ids": [VIDEO, "nv:sm9", VIDEO]}
        self.assertEqual(self.send("/playlists", dict(data, title="Test")).status_code, 403)
        self.headers = self.owner
        created = self.send("/playlists", dict(data, title="Test"))
        path = created.location.removeprefix(ROOT)
        items = path + "/items"
        self.assertEqual(self.send(items, data, headers=self.member()).status_code, 403)
        for bad in (dict(data, video_id=VIDEO), {"video_ids": [VIDEO, "nv:sm10"]}, {"video_ids": []}):
            self.assertEqual(self.send(items, bad).status_code, 400)
        added = self.send(items, data).json["entry_ids"]
        result = self.get(path).json
        self.assertEqual(result["revision"], created.json["revision"] + 1)
        self.assertEqual([row["id"] for row in result["items"]], data["video_ids"] * 2)
        self.assertEqual([row["entry_id"] for row in result["items"][3:]], added)

    def test_quota_and_failed_job(self):
        member = self.downloader()
        self.headers = self.token(["downloads:write"], member)
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO download_limits(user_id, hourly) VALUES (2, 1)")
        queue = self.app.extensions["downloads"]
        data = {"kind": "video", "video_id": VIDEO}
        with patch("backend.app.download", side_effect=OSError("private")), patch.object(queue, "start", side_effect=queue.drain):
            result = self.send("/downloads", data)
        self.assertEqual(result.status_code, 202)
        job = self.remote.get(result.location, headers=self.headers)
        self.assertEqual(job.json["state"], "failed")
        self.assertNotIn("private", job.text)
        denied = self.send("/downloads", data)
        self.assertEqual(denied.status_code, 429)
        self.assertIn("Retry-After", denied.headers)
        self.assertEqual(len(self.get("/jobs").json["items"]), 1)

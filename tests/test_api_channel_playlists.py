from contextlib import ExitStack
from unittest.mock import patch

from backend.accounts import database
from backend.channel_playlists import playlist_cards
from api_support import CHANNEL, THUMB, SessionTest, entry

DIRECTORY = "/channels/" + CHANNEL + "/playlists"
REQUEST = {"kind": "channel", "action": "playlists", "channel": CHANNEL}


class ChannelPlaylistTest(SessionTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO channels (id, name) VALUES (?, 'Example')", (CHANNEL,))
            db.execute("INSERT INTO videos (id, channel_id, list_position) VALUES ('11111111111', ?, 0)", (CHANNEL,))
        worker = self.app.extensions["downloads"]
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("backend.jobs.wait_for_source"))
        stack.enter_context(patch.object(worker, "start", side_effect=worker.drain))
        self.reader = stack.enter_context(patch("backend.channel_playlists.YoutubeDL"))
        self.extract = self.reader.return_value.__enter__.return_value.extract_info
        self.image = stack.enter_context(patch("backend.channels.fetch_image", return_value=("image/jpeg", b"cover")))
        self.created = {"id": "PL1", "title": "Created", "thumbnails": [{"url": THUMB}]}
        self.saved = {"url": "https://www.youtube.com/playlist?list=PL2", "title": "Shared"}
        self.extract.side_effect = [
            {"id": CHANNEL, "entries": [self.created]},
            {"id": CHANNEL, "entries": [self.saved, self.saved, {"id": "11111111111", "title": "Video"}]},
        ]

    def run_job(self, payload=REQUEST):
        result = self.send("/downloads", payload)
        self.assertEqual(result.status_code, 202, result.text)
        return self.remote.get(result.location, headers=self.headers).json

    def test_directory_keeps_uploads_and_imported_contents_separate(self):
        job = self.run_job()
        self.assertEqual(job["kind"], "channel")
        self.assertEqual(job["result"], {"channel_id": CHANNEL, "missing": 0, "playlists": 2})
        self.assertTrue(self.reader.call_args.args[0]["extract_flat"])
        self.assertEqual([c.args[0].split("/")[-1] for c in self.extract.call_args_list], ["playlists", "featured"])
        self.image.assert_called_once_with(THUMB)
        first = self.get(DIRECTORY + "?limit=1").json
        self.assertTrue(first["pagination"]["more"])
        rows = first["items"] + self.get(DIRECTORY + "?offset=1").json["items"]
        cards = {item["id"]: item for item in rows}
        self.assertEqual(set(cards), {"ytPL1", "ytPL2"})
        self.assertEqual(self.remote.get(cards["ytPL1"]["cover"]).data, b"cover")
        self.assertFalse(cards["ytPL2"]["imported"])
        self.assertEqual(self.get("/playlists").json["items"], [])
        self.assertEqual(self.get(DIRECTORY + "?source=unknown").json["items"], [])
        data = {"id": "PL2", "title": "Full title", "channel": "Another creator", "entries": [entry()]}
        with patch("backend.playlists.extract_playlist", return_value=data):
            self.run_job({"kind": "playlist", "playlist_id": "ytPL2"})
        shared = next(item for item in self.get(DIRECTORY).json["items"] if item["id"] == "ytPL2")
        self.assertTrue(shared["imported"])
        self.assertEqual((shared["creator"], shared["total"]), ("Another creator", 1))
        self.extract.side_effect = [{"id": CHANNEL, "entries": []}] * 2
        self.assertEqual(self.run_job()["result"]["playlists"], 0)
        self.assertEqual(self.get(DIRECTORY).json["items"], [])
        self.assertEqual(self.get("/playlists/ytPL2").json["total"], 1)
        with self.app.app_context():
            self.assertEqual(database().execute("SELECT list_position FROM videos").fetchone()[0], 0)

    @patch("backend.channel_playlists.nico_api")
    def test_nico_public_mylists_only(self, fetch):
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO channels (id, name) VALUES ('nv:42', 'Example')")
        item = {"id": 123, "name": "Demo", "isPublic": True, "itemsCount": 12, "owner": {"id": "42"}}
        fetch.side_effect = [
            {"mylists": [item, dict(item, id=321, isPublic=False)], "hasNext": True},
            {"mylists": [dict(item, id=456)], "hasNext": False},
        ]
        self.assertEqual(self.run_job(dict(REQUEST, channel="nv:42"))["result"]["playlists"], 2)
        rows = self.get("/channels/nv:42/playlists").json["items"]
        self.assertEqual([(row["id"], row["total"]) for row in rows], [("nv123", 12), ("nv456", 12)])
        self.extract.assert_not_called()

    def test_fallback_validation_and_permissions(self):
        self.run_job()
        self.extract.side_effect = ValueError()
        with patch("backend.channel_playlists.youtube_js", return_value={"channel_id": "wrong", "entries": []}):
            self.assertEqual(self.run_job()["state"], "failed")
        self.assertEqual(len(self.get(DIRECTORY).json["items"]), 2)
        with patch("backend.channel_playlists.youtube_js", return_value={"channel_id": CHANNEL,
                   "entries": [self.created, self.created]}) as fallback:
            self.assertEqual(self.run_job()["result"]["playlists"], 1)
            fallback.assert_called_once_with("channel", "https://www.youtube.com/channel/" + CHANNEL, "playlists")
        self.image.assert_called_once()
        for bad in ("@example", "nv:12", "https://example.com/"):
            self.assertEqual(self.send("/downloads", dict(REQUEST, channel=bad)).status_code, 404)
        with self.assertRaises(ValueError):
            playlist_cards({"id": CHANNEL, "entries": [{"id": "../invalid", "title": "Bad"}]}, CHANNEL)
        self.headers = self.member()
        self.assertEqual(self.send("/downloads", REQUEST).status_code, 403)
        self.assertEqual(self.get(DIRECTORY).status_code, 404)
        with self.app.app_context(), database() as db:
            db.execute("UPDATE videos SET original = 'video.webm'")
        self.assertEqual(self.get(DIRECTORY).json["items"], [])

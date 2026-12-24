import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from yt_dlp import parse_options

from backend.app import create_api_app
from backend.accounts import database
from backend.youtube import YoutubeDL, YoutubeIE
from support import SignedInTest, post, signup
from test_channels import page_data


def replay(time, key, text, *, paid=False):
    renderer = "liveChatPaidMessageRenderer" if paid else "liveChatTextMessageRenderer"
    message = {"id": key, "authorExternalChannelId": "private", "message": {"runs": [{"text": text}]}}
    action = {"addChatItemAction": {"item": {renderer: message}}}
    return {"replayChatItemAction": {"videoOffsetTimeMsec": str(time), "actions": [action]}}


class TimedCommentTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.key = "11111111111"
        self.folder = self.root / ("yt" + self.key)
        self.folder.mkdir()
        self.base = self.folder / self.folder.name
        self.base.with_suffix(".webm").write_bytes(b"movie")
        self.base.with_suffix(".info.json").write_text('{"title":"Example"}')
        self.chat = self.base.with_suffix(".live_chat.json")
        self.url = f"/watch/{self.key}/chat"

    def test_youtube_extractor_preserves_supplied_playback_position(self):
        properties = {"commentId": "one", "content": {"content": "Hello"}, "publishedTime": "1 week ago"}
        with YoutubeDL({"quiet": True}, auto_init=False) as ydl:
            extractor = YoutubeIE(ydl)
            entities = [{"payload": {"commentEntityPayload": {"properties": properties}}}]
            self.assertNotIn("playback_time", extractor._extract_comment(entities))
            properties["videoOffsetTimeMsec"] = "1234"
            comment = extractor._extract_comment(entities)
            self.assertEqual(comment["playback_time"], 1.234)
            self.assertGreater(comment["timestamp"], 1000000)

    @patch("backend.download.subprocess.run")
    def test_comment_update_also_imports_chat_when_available(self, run):
        self.client.get("/watch")

        def fetch(command, cwd, stdout, **kwargs):
            self.assertTrue(command[1].endswith("youtube.py"))
            options = parse_options(command[2:]).ydl_opts
            self.assertTrue(options["skip_download"] and options["getcomments"] and options["writesubtitles"])
            self.assertFalse(options["simulate"])
            self.assertIn("video", options["forceprint"])
            self.assertEqual(options["subtitleslangs"], ["live_chat"])
            stdout.write(b'[{"id":"first","text":"Saved","playback_time":0}]')
            stage = Path(cwd) / self.folder.name
            stage.mkdir()
            message = replay(1350, "one", "Hi ")
            runs = message["replayChatItemAction"]["actions"][0]["addChatItemAction"]["item"]
            runs["liveChatTextMessageRenderer"]["message"]["runs"].append({"emoji": {"shortcuts": [":wave:"]}})
            lines = [replay(120000, "later", "Encore!"), message, message, replay(0, "two", "Early", paid=True),
                     replay(-1, "negative", "Before"), replay("NaN", "bad", "Broken"), {}, {"replayChatItemAction": []}]
            (stage / self.chat.name).write_text("broken\n" + "\n".join(map(json.dumps, lines)))

        run.side_effect = fetch
        self.assertEqual(post(self.client, f"/watch/{self.key}/comments").status_code, 204)
        page = self.client.get("/watch")
        data = page_data(page, "watch")
        self.assertEqual(data["comments"], [{"id": "first", "text": "Saved", "playback_time": 0}])
        self.assertEqual(data["chat_url"], self.url)
        self.assertIn('aria-keyshortcuts="D"', page.text)
        self.assertNotIn("Encore!", page.text)
        self.assertNotIn(b"private", self.db_path.read_bytes())
        self.assertEqual(self.client.get(self.url).json["messages"], [[0, "Early"], [1.35, "Hi :wave:"]])
        self.assertEqual(self.client.get(self.url + "?start=90").json["messages"], [[120, "Encore!"]])
        self.assertEqual(self.client.get(self.url + "?start=-10").status_code, 400)
        self.assertEqual(self.client.get(self.url + "?start=oops").status_code, 400)
        self.assertEqual(self.client.get(f"/media/{self.key}/{self.chat.name}").status_code, 404)

    @patch("backend.download.extract")
    def test_replay_failure_keeps_the_last_chat_and_complete_comment_output(self, extract):
        self.chat.write_text(json.dumps(replay(1200, "one", "Hi")))
        self.client.get("/watch")

        def fetch(temp, folder, kind, stdout):
            stdout.write(b'[{"id":"two","text":"New","video_time":15}]')
            raise subprocess.CalledProcessError(1, ["yt-dlp"])

        extract.side_effect = fetch
        self.assertEqual(post(self.client, f"/watch/{self.key}/comments").status_code, 204)
        self.assertEqual(page_data(self.client.get("/watch"), "watch")["comments"][0]["playback_time"], 15)
        self.assertEqual(self.client.get(self.url).json["messages"], [[1.2, "Hi"]])

    def test_chat_and_overlay_need_comment_permission(self):
        self.chat.write_text(json.dumps(replay(1200, "a", "hi")))
        self.assertEqual(page_data(self.client.get("/watch"), "watch")["chat_url"], self.url)
        post(self.client, "/settings/signups", signup="open", category=1)
        post(self.client, "/settings/categories/1", name="Members", watch="on")
        member = self.web.test_client()
        signup(member, "viewer", "open")
        page = member.get("/watch")
        self.assertNotIn('id="scroll-comments"', page.text)
        self.assertNotIn("chat_url", page_data(page, "watch"))
        self.assertEqual(member.get(self.url).status_code, 403)
        post(self.client, "/settings/categories/1", name="Members", comments="on")
        self.assertEqual(member.get(self.url).status_code, 403)

    def test_upgrade_recovers_offsets_without_losing_merged_rows(self):
        self.base.with_suffix(".comments.json").write_text(json.dumps([
            {"id": "a", "text": "With time", "video_time": 2.5}, {"id": "b", "timestamp": 12345},
            {"id": "c", "playback_time": -1}, {"id": "d", "playback_time": True}]))
        self.client.get("/watch")
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO comments (video_id, position, id, text) VALUES (?, 4, 'extra', 'Earlier')", (self.key,))
            db.execute("ALTER TABLE comments DROP COLUMN playback_time")
            db.execute("ALTER TABLE imports DROP COLUMN live_chat")
        upgraded = create_api_app(self.app.config)
        with upgraded.app_context():
            result = database().execute("SELECT id, playback_time FROM comments ORDER BY position")
            self.assertEqual([tuple(row) for row in result],
                             [("a", 2.5), ("b", None), ("c", None), ("d", None), ("extra", None)])

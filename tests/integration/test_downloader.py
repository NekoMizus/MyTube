from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from yt_dlp import parse_options

from backend.app import create_api_app
from backend.download import extract
from backend.providers import listing_options
from support import SignedInTest, post, signup


class DownloaderTest(SignedInTest):
    url = "/settings/downloader"

    def save(self, config, **values):
        result = post(self.client, self.url, config=config, **values)
        self.assertEqual(result.status_code, 302)
        self.assertEqual(result.location, self.url + "?config=" + config)
        return self.client.get(result.location).text

    def test_admin_menu_and_access(self):
        self.assertIn(self.url, self.client.get("/settings").text)
        page = self.client.get(self.url).text
        self.assertIn('name="format"', page)
        self.assertIn("Prefer MP4", page)
        self.assertIn('name="socket_timeout"', page)
        for path in Path("config/yt-dlp").glob("*.conf"):
            self.assertIn(f'value="{path.stem}"', page)
            self.assertEqual(self.client.get(self.url, query_string={"config": path.stem}).status_code, 200)
        values = {"config": "video", "format": "mp4"}
        self.assertEqual(self.client.post(self.url, data=values).status_code, 403)
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertNotIn(self.url, member.get("/settings").text)
        self.assertEqual(member.get(self.url).status_code, 403)
        self.assertEqual(post(member, self.url, **values).status_code, 403)
        self.assertNotIn('value="mp4" selected', self.client.get(self.url).text)

    def test_cookie_upload_and_removal(self):
        path = self.url + "/cookies"
        file = self.app.config["DOWNLOADER_COOKIES"]
        data = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tprivate-value\n"
        self.assertIn('name="cookies"', self.client.get(self.url).text)
        self.assertEqual(self.client.post(path, data={"action": "remove"}).status_code, 403)
        response = post(self.client, path, action="upload", config="watch",
                        cookies=(BytesIO(data + b"#" * 20000), "../ignored.txt"))
        self.assertEqual(response.location, self.url + "?config=watch")
        page = self.client.get(response.location).text
        self.assertIn("Replace file", page)
        self.assertNotIn("private-value", page)
        self.assertTrue(file.read_bytes().startswith(data))
        for invalid in (b"not a cookie", b"\xff"):
            response = post(self.client, path, action="upload", cookies=(BytesIO(invalid), "bad.txt"))
            self.assertIn("notice error", self.client.get(response.location).text)
            self.assertTrue(file.read_bytes().startswith(data))
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(post(member, path, action="remove").status_code, 403)
        self.assertTrue(file.exists())
        self.assertEqual(post(self.client, path, action="remove").status_code, 302)
        self.assertFalse(file.exists())

    def test_invalid_configuration_cannot_change_saved_options(self):
        self.save("video", format="mp4", socket_timeout="50")
        for invalid in ({"config": "../video"}, {"config": "video", "output": "elsewhere"},
                        {"config": "video", "format": ["best", "mp4"]},
                        {"config": "comments", "format": "best"}):
            self.assertEqual(post(self.client, self.url, **invalid).status_code, 400)
        for key, value in (("format", "--exec"), ("height", "0"), ("socket_timeout", "0"),
                           ("retries", "1.5"), ("concurrent_fragments", "99"), ("limit_rate", "9" * 5000)):
            fields = {"config": "video", "format": "best", "socket_timeout": "20", key: value}
            self.assertIn('role="alert"', post(self.client, self.url, **fields).text)
        page = self.client.get(self.url).text
        self.assertIn('value="mp4" selected', page)
        self.assertIn('value="50"', page)

    @patch("backend.download.previews")
    @patch("backend.download.subprocess.run")
    def test_first_watch_inherits_video_settings_and_keeps_required_files(self, run, previews):
        self.save("video", format="mp4", height="720", limit_rate="512", socket_timeout="45")
        self.save("watch", socket_timeout="60", concurrent_fragments="3")

        def fetch(command, cwd, **kwargs):
            stage = Path(cwd) / "yt11111111111"
            stage.mkdir()
            (stage / (stage.name + ".mp4")).write_bytes(b"video")
            (stage / (stage.name + ".info.json")).write_text('{"title":"Example"}')

        run.side_effect = fetch
        headers = {"X-CSRF-Token": self.token, "X-MyTube": "watch"}
        self.assertEqual(self.client.post("/watch/download/11111111111", headers=headers).status_code, 204)
        command = run.call_args.args[0]
        parsed = parse_options(command[command.index("--ignore-config"):])
        self.assertEqual(parsed.urls, ["https://www.youtube.com/watch?v=11111111111"])
        opts = parsed.ydl_opts
        self.assertIn("ext=mp4", opts["format"])
        self.assertIn("height<=720", opts["format"])
        self.assertEqual(opts["socket_timeout"], 60)
        self.assertEqual(opts["ratelimit"], 512 * 1024)
        self.assertEqual(opts["concurrent_fragment_downloads"], 3)
        self.assertTrue(opts["writeinfojson"] and opts["writethumbnail"] and opts["noplaylist"])
        self.assertFalse(opts["getcomments"])
        self.assertIn("before_dl", opts["print_to_file"])

    def options(self, kind, *args, nico=False):
        folder = self.root / ("nvsm9" if nico else "yt11111111111")
        with self.app.app_context(), patch("backend.download.subprocess.run") as run:
            extract(self.root.parent, folder, kind, *args)
        command = run.call_args.args[0]
        return parse_options(command[command.index("--ignore-config"):]).ydl_opts

    def test_video_overrides_reset_and_fallback(self):
        default = self.options("video")
        self.save("video", format="mp4", height="480", limit_rate="2048", retries="0")
        self.save("watch", format="best", height="any", limit_rate="0")
        combined = self.options("watch")
        self.assertEqual(combined["format"], "bv*+ba/b")
        self.assertIsNone(combined["ratelimit"])
        video = self.options("video", nico=True)
        self.assertEqual(video["retries"], 0)
        self.assertEqual(video["format"], "bv[ext=mp4][height<=480]+ba[ext=m4a]/b[ext=mp4][height<=480]/"
                         "bv*[height<=480]+ba/b[height<=480]")
        self.save("video", format="", height="", limit_rate="", retries="")
        reset = self.options("video")
        for key in ("format", "retries", "ratelimit"):
            self.assertEqual(reset[key], default[key])

    def test_queue_defaults_and_task_overrides(self):
        page = self.client.get(self.url + "?config=queue").text
        self.assertIn("Queue rate limits", page)
        self.assertIn('name="job_delay"', page)
        for kind in ("video", "watch", "dub"):
            options = self.options(kind)
            self.assertEqual(options["ratelimit"], 2048 * 1024)
            self.assertEqual(options["sleep_interval_requests"], 2)
            self.assertEqual(options["sleep_interval"], 2)
            self.assertEqual(options["concurrent_fragment_downloads"], 1)
            self.assertEqual(options["fragment_retries"], 3)
            self.assertEqual(options["retries"], 3)
            for retry in ("http", "fragment", "extractor"):
                wait = options["retry_sleep_functions"][retry]
                self.assertGreater(wait(1), 0)
                self.assertGreater(wait(2), wait(1))
        self.save("queue", job_delay="60", sleep_requests="5", limit_rate="900")
        self.assertEqual(self.options("watch")["ratelimit"], 900 * 1024)
        self.assertEqual(self.options("comments")["sleep_interval_requests"], 5)
        with self.app.app_context():
            self.assertEqual(listing_options("shorts", videos=True)["sleep_interval_requests"], 5)
        self.save("video", limit_rate="100", sleep_requests="0")
        self.assertEqual(self.options("watch")["ratelimit"], 100 * 1024)
        self.assertEqual(self.options("watch")["sleep_interval_requests"], 0)
        self.save("watch", limit_rate="0")
        self.assertIsNone(self.options("watch")["ratelimit"])

    def test_comment_settings_preserve_extractor_flags_and_isolation(self):
        self.save("comments", comment_sort="top", max_comments="250", sleep_requests="2", ip_version="4")
        comments = self.options("comments")
        self.assertEqual(comments["extractor_args"]["youtube"], {
            "skip": ["hls", "dash", "translated_subs"], "comment_sort": ["top"], "max_comments": ["250"],
        })
        self.assertEqual(comments["source_address"], "0.0.0.0")
        self.assertTrue(comments["getcomments"] and comments["skip_download"])
        self.assertEqual(comments["sleep_interval_requests"], 2)
        self.save("metadata", manifests="skip")
        details = self.options("metadata")
        self.assertTrue(details["writeinfojson"] and details["skip_download"])
        self.assertFalse(details["getcomments"])
        self.assertEqual(details["extractor_args"]["youtube"], {"skip": ["hls", "dash", "translated_subs"]})
        self.save("nico-comments", sleep_subtitles="4")
        nico = self.options("nico-comments", nico=True)
        self.assertEqual(nico["subtitleslangs"], ["comments"])
        self.assertEqual(nico["sleep_interval_subtitles"], 4)
        self.assertNotIn("youtube", nico["extractor_args"])

    def test_player_asset_formats_and_requested_language(self):
        for source, manual, auto in (("manual", True, False), ("auto", False, True), ("", True, True)):
            self.save("subtitles", subtitle_source=source)
            subs = self.options("subtitles", "--sub-langs", "pt-BR")
            self.assertEqual((subs["writesubtitles"], subs["writeautomaticsub"]), (manual, auto))
            self.assertEqual(subs["subtitleslangs"], ["pt-BR"])
            self.assertEqual(subs["postprocessors"][0]["format"], "vtt")
        self.save("dub", audio_quality="192")
        audio = self.options("dub", "--format", "ba[language=es]")
        self.assertEqual(audio["format"], "ba[language=es]")
        self.assertEqual(audio["postprocessors"][0]["preferredquality"], "192")
        self.assertEqual(audio["postprocessors"][0]["preferredcodec"], "m4a")
        self.save("thumbnail", thumbnail_format="webp")
        image = self.options("thumbnail", nico=True)
        self.assertTrue(image["skip_download"] and image["writethumbnail"])
        self.assertEqual(image["postprocessors"][0]["format"], "webp")

    def test_listing_settings_survive_restart_and_reset(self):
        self.save("playlist", socket_timeout="40", approximate_date="off", extractor_retries="0")
        self.save("channel", socket_timeout="55", approximate_date="on")
        with create_api_app(self.app.config.copy()).app_context():
            playlist = listing_options("playlist", videos=False)
            channel = listing_options("channel", videos=True)
        self.assertEqual(playlist["socket_timeout"], 40)
        self.assertEqual(playlist["playlist_items"], "0")
        self.assertNotIn("approximate_date", playlist["extractor_args"]["youtubetab"])
        self.assertEqual(channel["socket_timeout"], 55)
        self.assertEqual(channel["extractor_retries"], 0)
        self.assertTrue(channel["extract_flat"] and channel["skip_download"])
        self.assertNotIn("playlist_items", channel)
        self.assertIn("approximate_date", channel["extractor_args"]["youtubetab"])
        self.save("channel", socket_timeout="", approximate_date="")
        with self.app.app_context():
            self.assertEqual(listing_options("channel", videos=True)["socket_timeout"], 40)
        self.save("playlist", socket_timeout="", approximate_date="", extractor_retries="")
        with self.app.app_context():
            options = listing_options("channel", videos=True)
            self.assertEqual(options["socket_timeout"], 20)
            self.assertIn("approximate_date", options["extractor_args"]["youtubetab"])

    def test_shorts_inherits_playlist_and_keeps_channel_options_separate(self):
        self.save("playlist", extractor_retries="2")
        self.save("channel", socket_timeout="55")
        self.save("shorts", socket_timeout="45", approximate_date="off")
        with self.app.app_context():
            shorts = listing_options("shorts", videos=True)
            channel = listing_options("channel", videos=True)
        self.assertTrue(shorts["extract_flat"] and shorts["skip_download"])
        self.assertFalse(shorts["getcomments"])
        self.assertEqual(shorts["socket_timeout"], 45)
        self.assertEqual(shorts["extractor_retries"], 2)
        self.assertNotIn("approximate_date", shorts["extractor_args"]["youtubetab"])
        self.assertEqual(channel["socket_timeout"], 55)
        self.assertIn("approximate_date", channel["extractor_args"]["youtubetab"])

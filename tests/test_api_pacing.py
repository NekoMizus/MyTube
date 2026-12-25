from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from flask import g
from yt_dlp import YoutubeDL
from yt_dlp.networking.common import Response
from yt_dlp.networking.exceptions import HTTPError

from api_support import SessionTest, THUMB
from backend.accounts import database
from backend.app import create_api_app
from backend.channels import cache_images, fetch_image
from backend.nico_channels import fetch
from backend.pacing import SourceBusy
from backend.playlists import extract_playlist
from backend.providers import metadata, youtube_js
from backend.youniverse import Archive


class QueuePacingTest(SessionTest):
    def setUp(self):
        super().setUp()
        self.now = 1000
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("backend.jobs.time", lambda: self.now))
        self.wait = stack.enter_context(patch("backend.jobs.sleep", side_effect=self.advance))

    def advance(self, seconds):
        self.assertFalse(database().in_transaction)
        self.now += seconds

    def batch(self, *keys, headers=None):
        worker = self.app.extensions["downloads"]
        with patch.object(worker, "start"):
            data = {"video_ids": [f"{key:011}" for key in keys]}
            response = self.send("/downloads/batch", data, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["queued"], len(keys))
        worker.drain()

    def test_admin_batch_waits_after_completion_and_across_restart(self):
        starts = []

        def download(folder):
            starts.append(self.now)
            self.advance(8)
            if len(starts) == 2:
                raise OSError()

        with patch("backend.app.download", download):
            self.batch(1, 2)
            self.assertEqual(starts, [1000, 1023])
            self.now += 30
            self.app = create_api_app(self.app.config.copy())
            self.remote = self.app.test_client(use_cookies=False)
            self.batch(3)
            self.assertEqual(starts, [1000, 1023, 1151])
            self.now += 20
            self.batch(4)
            self.assertEqual(starts[-1], 1179)

    def test_settings_validate_atomically_reset_and_apply_to_waiting_jobs(self):
        path = "/admin/downloader/queue"
        for invalid in ("-1", "3601", 2, True, "1.5"):
            response = self.send(path, {"job_delay": invalid, "limit_rate": "1"}, "PATCH")
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.get("/admin/downloader").json["configs"]["queue"]["values"], {})
        self.assertEqual(self.send(path, {"job_delay": "30"}, "PATCH").status_code, 204)

        def change_delay(seconds):
            self.advance(seconds)
            current = self.get("/queue").json["items"][0]
            self.assertEqual(current["progress"], {"stage": "Waiting for download rate limit", "eta": 30})
            self.assertEqual(self.send(path, {"job_delay": "0"}, "PATCH").status_code, 204)

        self.wait.side_effect = change_delay
        with patch("backend.app.download") as run:
            self.batch(1, 2, 3)
            self.assertEqual(run.call_count, 3)
            self.wait.assert_called_once_with(5)
            self.assertEqual(self.send(path, {"job_delay": None}, "PATCH").status_code, 204)
            self.wait.side_effect = self.advance
            self.batch(4)
            self.assertEqual(self.now, 1020)

    def test_revocation_during_wait_skips_handler_and_preserves_timing(self):
        member = self.member()
        self.send("/admin/users/2", {"overrides": {"download": "allow"}}, "PATCH")

        def revoke(seconds):
            self.advance(seconds)
            self.send("/admin/users/2", {"overrides": {"download": "deny"}}, "PATCH")

        self.wait.side_effect = revoke
        with patch("backend.app.download") as run:
            self.batch(1, 2, headers=member)
            run.assert_called_once()
            self.assertEqual(self.get("/jobs").json["items"][0]["status"], 403)
            self.batch(3)
            self.assertEqual(self.now, 1015)

    def test_worker_throttle_stops_fallback_and_respects_retry_after(self):
        def busy(command, cwd, **kwargs):
            (Path(cwd) / "retry-after").write_text("180")
            raise subprocess.CalledProcessError(1, command)

        with patch("backend.download.subprocess.run", busy), patch("backend.download.youtube_js") as fallback:
            self.batch(1)
            fallback.assert_not_called()
        self.assertIn("slow down", self.get("/jobs").json["items"][0]["error"]["message"])
        with patch("backend.app.download"):
            self.batch(2)
        self.assertEqual(self.now, 1180)

    def test_bulk_queue_is_independent_and_storage_skips_waits(self):
        with patch("backend.app.download"):
            self.batch(1)
        for name, kind in (("bulk", "youniverse"), ("downloads", "storage"), ("bulk", "youniverse")):
            with self.app.app_context(), database() as db:
                db.execute("INSERT INTO jobs (user_id, kind, payload) VALUES (1, ?, '{}')", (kind,))
            worker = self.app.extensions[name]
            with patch.dict(worker.handlers, {kind: lambda: None}):
                worker.drain()
            if kind == "storage":
                self.assertEqual(self.now, 1000)
        self.assertEqual(self.now, 1015)

    def test_queued_images_and_nico_pages_are_spaced_and_stop_on_429(self):
        with self.app.app_context(), patch("requests.get") as get, patch("backend.downloader.sleep") as delay, \
                patch("backend.downloader.monotonic", return_value=5):
            g.running_job = {"id": 1}
            g.queue_options = {"thumbnail_delay": 1, "sleep_requests": 2}
            image = get.return_value.__enter__.return_value
            image.status_code = 404
            fetch_image(THUMB)
            delay.assert_not_called()
            fetch_image(THUMB)
            delay.assert_called_once_with(1)
            fetch("https://nvapi.nicovideo.jp/", {})
            delay.assert_called_with(2)
            image.status_code = 429
            image.headers = {"Retry-After": "240"}
            with self.assertRaises(SourceBusy) as error:
                fetch_image(THUMB)
            self.assertEqual(error.exception.delay, 240)

    def test_listing_throttle_does_not_retry_or_switch_providers(self):
        response = Response(BytesIO(), "https://www.youtube.com/", {"Retry-After": "240"}, status=503)
        with self.app.app_context(), \
                patch.object(YoutubeDL, "urlopen", side_effect=HTTPError(response)) as send:
            with self.assertRaises(SourceBusy) as error:
                metadata(lambda: extract_playlist("ytPL" + "a" * 32, "discover"), self.fail)
            self.assertEqual(error.exception.delay, 240)
            send.assert_called_once()

    def test_throttled_artwork_keeps_completed_images(self):
        entries = {str(n): {"thumbnail": THUMB} for n in range(3)}
        with self.app.app_context(), patch("backend.channels.fetch_image") as fetch_art:
            fetch_art.side_effect = [("image/webp", b"saved"), SourceBusy()]
            with self.assertRaises(SourceBusy):
                cache_images(list(entries), entries)
            self.assertEqual(fetch_art.call_count, 2)
            self.assertEqual(database().execute("SELECT image FROM thumbnails WHERE id = '0'").fetchone()[0], b"saved")

    def test_retry_after_date_invalid_and_upper_bound(self):
        with patch("backend.pacing.time", return_value=60):
            self.assertEqual(SourceBusy("Thu, 01 Jan 1970 00:03:00 GMT").delay, 120)
        self.assertEqual(SourceBusy("bad date").delay, 0)
        self.assertEqual(SourceBusy("9999999").delay, 86400)

    def test_archive_speed_and_node_delay(self):
        def node(command, cwd, input, **kwargs):
            self.assertEqual(json.loads(input)["delay"], 4)
            (Path(cwd) / "metadata.json").write_text("{}")

        self.app.config["NODE"] = "node"
        with self.app.app_context(), patch("backend.providers.subprocess.run", node), \
                patch("backend.youniverse.monotonic", return_value=1), patch("backend.youniverse.sleep") as delay:
            g.queue_options = {"limit_rate": 2, "sleep_requests": 4}
            youtube_js("video", "11111111111", "metadata")
            archive = Archive("unused", 0)
            with patch("requests.get") as get:
                response = get.return_value.__enter__.return_value
                response.status_code = 200
                response.raw = BytesIO(b"x" * 4096)
                archive.read(1024)
                archive.read(1024)
                delay.assert_called_once_with(0.5)
                archive.close()

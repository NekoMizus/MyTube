import gzip
import json
from threading import Event
import time
from unittest.mock import patch

from backend.accounts import database
from backend.youniverse import PAGE
from support import SignedInTest, post, signup
from test_channels import page_data

CHANNEL = "UC" + "x" * 22


def video(index):
    return json.dumps({"display_id": f"{index:011}", "channel_id": CHANNEL, "title": f"Cat {index}",
                       "tags": "paws, kittens", "upload_date": "2018-06-07 00:00:00", "like_count": 12.0,
                       "categories": "Pets", "view_count": 42.0, "description": "private-description"})


class ImportTest(SignedInTest):
    def load(self, dataset, content, *args):
        path = self.root.parent / (dataset + ".gz")
        with gzip.open(path, "wt") as stream:
            stream.write(content)
        result = self.app.test_cli_runner().invoke(args=["import-youniverse", dataset, str(path), *args])
        self.assertEqual(result.exit_code, 0, (result.output, result.exception))
        return json.loads(result.output)

    def test_cli_bounded_replay_joins_channels_and_keeps_live_data(self):
        self.load("channels", "channel\tname_cc\tsubscribers_cc\n" + CHANNEL + "\tCats & friends\t10000\n")
        batch = "\n".join([video(1), "null", "bad", video(2)])
        self.assertEqual(self.load("videos", batch, "--limit", "2"), {"processed": 2, "inserted": 1, "invalid": 1})
        self.assertEqual(self.load("videos", batch), {"processed": 4, "inserted": 1, "invalid": 2})
        self.assertEqual(self.load("videos", batch)["inserted"], 0)
        response = self.client.get("/")
        self.assertNotIn("private-description", response.text)
        item = page_data(response)["videos"][0]
        self.assertEqual(item["channel"], "Cats & friends")
        self.assertEqual(item["topic"], "Pets")
        self.assertEqual(item["tags"], ["paws", "kittens"])
        self.assertFalse(item["local"])
        preview = page_data(self.client.get(item["url"]), "watch")
        self.assertEqual(preview["video"]["title"], item["title"])
        self.assertEqual(preview["video"]["channel"], item["channel"])
        self.assertFalse(preview["has_info"])
        self.assertEqual(preview["sources"], [])
        self.assertEqual([v["id"] for v in preview["related"]], ["00000000002"])
        folder = self.root / ("yt" + item["id"])
        folder.mkdir()
        (folder / (folder.name + ".info.json")).write_text('{"title":"Better"}')
        videos = page_data(self.client.get("/"))["videos"]
        self.assertEqual(len(videos), 2)
        self.assertEqual(videos[0]["title"], "Better")
        post(self.client, "/settings/signups", signup="open", category=1)
        member = self.web.test_client()
        signup(member, "viewer", "open")
        self.assertEqual(page_data(member.get("/"))["videos"], [])
        self.assertEqual(post(member, "/settings/youniverse", dataset="channels", limit=1000).status_code, 403)

    def test_indexed_search_outside_home_page(self):
        self.load("videos", "\n".join(video(i) for i in range(1500)))
        self.assertEqual(len(page_data(self.client.get("/"))["videos"]), PAGE)
        self.assertEqual(page_data(self.client.get("/?q=Cat+1499"))["videos"][0]["title"], "Cat 1499")
        self.assertEqual(page_data(self.client.get("/?q=00000001499"))["videos"][0]["title"], "Cat 1499")

    @patch("backend.youniverse.requests.get")
    def test_remote_job_confirmation_and_limited_stream(self, get):
        import io
        ready, release = Event(), Event()

        def remote(url, **kwargs):
            self.assertTrue(url.startswith("https://zenodo.org/records/4650046/"))
            self.assertTrue(kwargs["stream"])
            ready.set()
            release.wait(5)
            return response

        response = get.return_value
        opened = response.__enter__.return_value
        opened.status_code = 200
        opened.raw = io.BytesIO(gzip.compress((video(1) + "\n" + video(2)).encode()))
        get.side_effect = remote
        url = "/settings/youniverse"
        self.assertEqual(post(self.client, url, dataset="other", limit=1).status_code, 400)
        self.assertEqual(post(self.client, url, dataset="videos", limit=0).status_code, 302)
        get.assert_not_called()
        try:
            self.assertEqual(post(self.client, url, dataset="videos", limit=1).status_code, 302)
            self.assertTrue(ready.wait(3))
            self.assertFalse(self.app.extensions["downloads"].busy)
        finally:
            release.set()
        for _ in range(100):
            if not self.app.extensions["bulk"].busy:
                break
            time.sleep(.02)
        with self.app.app_context():
            self.assertEqual(database().execute("SELECT count(*) FROM seed_videos").fetchone()[0], 1)
        self.assertIn("YouNiverse videos import", self.client.get("/settings/logs").text)

    @patch("backend.youniverse.requests.get")
    def test_double_gzip_and_split_responses(self, get):
        from io import BytesIO
        from unittest.mock import MagicMock
        from backend.youniverse import remote_import

        content = gzip.compress(gzip.compress("\n".join(video(i) for i in range(6)).encode()))
        def get_chunk(url, headers, **kwargs):
            self.assertEqual(headers["Accept-Encoding"], "identity")
            start = int(headers["Range"].split("=")[1].split("-")[0])
            end = min(len(content), start + 53)
            response = MagicMock()
            opened = response.__enter__.return_value
            opened.status_code = 206
            opened.headers = {"Content-Range": f"bytes {start}-{end - 1}/{len(content)}"}
            opened.raw = BytesIO(content[start:end])
            return response

        get.side_effect = get_chunk
        with self.app.app_context():
            result = remote_import("videos", 20)
        self.assertGreater(get.call_count, 1)
        self.assertEqual(result, {"processed": 6, "inserted": 6, "invalid": 0})

    @patch("backend.youniverse.requests.get")
    def test_partial_import_rejects_skipped_bytes(self, get):
        from io import BytesIO
        from backend.youniverse import remote_import

        response = get.return_value.__enter__.return_value
        response.status_code = 206
        response.headers = {"Content-Range": "bytes 10-29/10000"}
        response.raw = BytesIO(b"x" * 20)
        with self.app.app_context(), self.assertRaisesRegex(OSError, "Unexpected dataset range"):
            remote_import("videos", 10)

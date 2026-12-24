import json
from pathlib import Path
from unittest.mock import patch

from yt_dlp import parse_options

from support import SignedInTest, post
from test_channels import page_data


class MetadataTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.key = "11111111111"
        self.folder = self.root / ("yt" + self.key)
        self.folder.mkdir()
        self.base = self.folder / self.folder.name
        self.base.with_suffix(".mp4").write_bytes(b"movie")
        self.base.with_suffix(".info.json").write_text(json.dumps({
            "title": "Example", "description": "First", "view_count": 1, "like_count": 0,
            "comment_count": 2, "tags": ["One", None],
            "comments": [{"id": "x", "text": "Integrated"}], "formats": [{"url": "private-url"}]
        }))
        self.base.with_suffix(".comments.json").write_text('[{"id":"y","text":"Manual"}]')
        self.url = f"/watch/{self.key}/metadata"

    @patch("subprocess.run")
    def test_versions_metrics_and_imported_comments(self, run):
        first = page_data(self.client.get("/watch"), "watch")
        self.assertEqual([c["text"] for c in first["comments"]], ["Manual", "Integrated"])
        self.assertEqual(len(first["video"]["versions"]), 1)
        raw = {"title": "New title", "description": "Edited", "view_count": 20, "like_count": 2,
               "tags": ["Two"], "formats": [{"url": "private-url"}], "comments": [{"id": "x"}]}

        def fetch(command, cwd, **kwargs):
            options = parse_options(command[command.index("--ignore-config"):]).ydl_opts
            self.assertTrue(options["skip_download"])
            self.assertFalse(options["getcomments"])
            self.assertFalse(options["writesubtitles"])
            stage = Path(cwd) / self.folder.name
            stage.mkdir()
            (stage / self.base.with_suffix(".info.json").name).write_text(json.dumps(raw))

        run.side_effect = fetch
        for views in (20, 20, 40):
            raw["view_count"] = views
            self.assertEqual(post(self.client, self.url).status_code, 204)
        result = self.client.get("/watch")
        self.assertNotIn(b"private-url", result.data)
        item = page_data(result, "watch")
        self.assertEqual([v["description"] for v in item["video"]["versions"]], ["Edited", "First"])
        self.assertEqual([v["views"] for v in item["video"]["growth"]], [40, 20, 1])
        self.assertEqual(len(item["comments"]), 2)
        self.assertEqual(self.base.with_suffix(".mp4").read_bytes(), b"movie")
        self.assertNotIn(b"private-url", self.db_path.read_bytes())

    @patch("backend.download.extract")
    def test_comment_refresh_adds_and_updates_without_losing_omitted_rows(self, extract):
        self.client.get("/watch")
        records = [{"id": "y", "text": "Edited"}, {"id": "z", "text": "New"}, {"id": "z", "text": "Duplicate"}]

        def fetch(temp, folder, kind, stdout):
            self.assertEqual(kind, "comments")
            stdout.write(json.dumps(records).encode())

        extract.side_effect = fetch
        url = f"/watch/{self.key}/comments"
        self.assertEqual(post(self.client, url).status_code, 204)
        records.clear()
        self.assertEqual(post(self.client, url).status_code, 204)
        current = page_data(self.client.get("/watch"), "watch")
        self.assertEqual([c["text"] for c in current["comments"]], ["Edited", "Integrated", "New"])
        self.assertEqual(len(current["video"]["versions"]), 1)
        self.assertEqual(self.base.with_suffix(".mp4").read_bytes(), b"movie")

    @patch("backend.download.extract")
    def test_missing_fields_survive_partial_refresh_and_explicit_empty_description_is_saved(self, extract):
        self.client.get("/watch")
        raw = {"title": "New title", "view_count": 4}

        def fetch(temp, folder, kind):
            stage = Path(temp) / folder.name
            stage.mkdir()
            (stage / self.base.with_suffix(".info.json").name).write_text(json.dumps(raw))

        extract.side_effect = fetch
        self.assertEqual(post(self.client, self.url).status_code, 204)
        video = page_data(self.client.get("/watch"), "watch")["video"]
        self.assertEqual(video["tags"], ["One"])
        self.assertEqual(video["comment_count"], 2)
        self.assertEqual(video["like_count"], 0)
        self.assertEqual(video["description"], "First")
        self.assertEqual(len(video["versions"]), 1)
        raw.update(description="", tags=[], comment_count=0)
        self.assertEqual(post(self.client, self.url).status_code, 204)
        video = page_data(self.client.get("/watch"), "watch")["video"]
        self.assertEqual(video["tags"], [])
        self.assertEqual(video["comment_count"], 0)
        self.assertEqual([v["description"] for v in video["versions"]], ["", "First"])

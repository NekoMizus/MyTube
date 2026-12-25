"""Optional Chromium check. See docs/api.md for dependencies and the command."""

from contextlib import ExitStack, contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
from threading import Thread
import time
from unittest.mock import patch

from werkzeug.serving import make_server

from backend.accounts import database
from backend.jobs import report_progress
from backend.library import index_download
from support import SignedInTest
from website.app import create_app as create_website


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def run():
    case = SignedInTest()
    with ExitStack() as stack:
        stack.callback(case.doCleanups)
        case.setUp()
        fixture = case.root.parent / "demo.webm"
        archive = case.root.parent / "archive"
        archive.mkdir()
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=480x270:rate=15",
                        "-t", "6", "-an", "-c:v", "libvpx", "-threads", "2", "-speed", "8", str(fixture)], check=True)

        def write(folder):
            folder.mkdir()
            base = folder / folder.name
            shutil.copyfile(fixture, base.with_suffix(".webm"))
            title = {"yt11111111111": "My local demo", "yt00000000050": "Episode 50"}.get(folder.name, "Website download")
            info = {"title": title, "channel": "Test"}
            if folder.name == "yt33333333333":
                info.update(channel="Series", related=[
                    {"id": "44444444444", "title": "Extra"},
                    {"id": "55555555555", "title": "Website download sequel", "channel": "Series"},
                    {"id": "66666666666", "title": "Bonus"},
                ])
            base.with_suffix(".info.json").write_text(json.dumps(info))
            base.with_suffix(".en.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:03.000\nHello!\n")

        def download(folder):
            time.sleep(0.4)
            write(folder)
            index_download(folder)

        write(case.root / "yt11111111111")
        with case.app.app_context(), database() as db:
            index_download(case.root / "yt11111111111")
            # Leave a waiting request for Clear queue before the first worker starts.
            db.execute("INSERT INTO jobs (user_id, kind, payload) VALUES (1, 'watch', ?)",
                       (json.dumps({"video_id": "99999999999"}),))
            db.execute("INSERT INTO channels (id, name, metadata_updated) VALUES (?, 'Test', CURRENT_TIMESTAMP)",
                       ("UC" + "a" * 22,))
            db.execute("UPDATE videos SET channel_id = ? WHERE id = '11111111111'", ("UC" + "a" * 22,))
            channel = "UC" + "b" * 22
            db.execute("INSERT INTO channels (id, name, metadata_updated) VALUES (?, 'Studio', CURRENT_TIMESTAMP)",
                       (channel,))
            db.executemany("""
                INSERT INTO videos(id, title, channel_id, channel, list_position, is_short)
                VALUES (?, ?, ?, 'Studio', ?, ?)
            """, [(f"{i:011}", f"Episode {i}", channel, i, i == 50) for i in range(1, 51)])
        def playlists(url, expected_id):
            report_progress("Saving thumbnails", completed=2, total=5)
            time.sleep(3)
            return {"ytPL1": {"title": "Studio's picks", "playlist_count": 1}}

        stack.enter_context(patch("backend.channel_playlists.extract_cards", playlists))
        stack.enter_context(patch("backend.playlists.extract_playlist", return_value={
            "id": "PL1", "title": "Studio's picks", "entries": [{"id": "11111111111", "title": "My local demo"}]}))
        stack.enter_context(patch("backend.app.download", download))
        stack.enter_context(patch("backend.api.catalog.sponsor_segments", return_value=[]))
        stack.enter_context(patch.dict(case.app.extensions["downloads"].handlers, thumbnail=lambda **params: None))
        stack.enter_context(patch.dict(case.app.extensions["bulk"].handlers,
                                      youniverse=lambda **params: {"processed": 1, "inserted": 1, "invalid": 0}))
        stack.enter_context(patch("backend.search.youtube_search", return_value=[{"id": "22222222222", "title": "Remote demo"}]))
        handler = partial(SimpleHTTPRequestHandler, directory="examples/client")
        ui = stack.enter_context(running(ThreadingHTTPServer(("127.0.0.1", 0), handler)))
        api = stack.enter_context(running(make_server("127.0.0.1", 0, case.app, threaded=True)))
        client = create_website({"TESTING": True, "API_URL": api, "SECRET_KEY": "test-website-key"})
        website = stack.enter_context(running(make_server("127.0.0.1", 0, client, threaded=True)))
        subprocess.run(["node", str(Path(__file__).with_suffix(".cjs")), website, ui, api, str(archive)],
                       check=True, timeout=90)


if __name__ == "__main__":
    run()

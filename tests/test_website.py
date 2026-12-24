"""Website boundary tests. These run with the website dependencies alone."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import requests

from website.app import create_app, signing_key

SERVER = "https://library.example"
TOKEN = "ms_" + "a" * 43
CSRF = {"X-CSRF-Token": "form-key"}


def upstream(status=200, body=None, **headers):
    return Mock(status_code=status, content=json.dumps(body or {}).encode(),
                headers={"Content-Type": "application/json", **headers})


class WebsiteTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "API_URL": SERVER, "SECRET_KEY": "test-website-key"})
        self.client = self.app.test_client()
        with self.client.session_transaction() as cookie:
            cookie.update(sid=TOKEN, csrf=CSRF["X-CSRF-Token"])

    def test_configuration_accepts_origins_and_versioned_urls_only(self):
        for url in ("http://127.0.0.1:5001", "http://[::1]:8000", "http://localhost", SERVER):
            for suffix in ("", "/", "/api/v1", "/api/v1/"):
                with self.subTest(url=url, suffix=suffix):
                    self.assertEqual(create_app({"API_URL": url + suffix, "SECRET_KEY": "key"}).config["API_URL"],
                                     url + "/api/v1")
        for url in ("", "http://remote.example", "https://user:secret@host", "https://host:0",
                    "https://bad host", "ftp://host", SERVER + "/api/v2", SERVER + "?a=b", SERVER + "#test"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                create_app({"API_URL": url, "SECRET_KEY": "key"})

    def test_website_key_is_private_and_stable_across_workers(self):
        with TemporaryDirectory() as folder, ThreadPoolExecutor(max_workers=4) as workers:
            keys = list(workers.map(signing_key, [folder] * 12))
            self.assertEqual(len(set(keys)), 1)
            key = Path(folder) / "website.key"
            self.assertEqual(key.read_bytes(), keys[0])
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)

    @patch("requests.Session.request")
    def test_browser_credentials_stop_at_the_website(self, send):
        send.return_value = upstream(body={"username": "owner"}, **{"Set-Cookie": "private=upstream", "Server": "private"})
        headers = {**CSRF, "Origin": "https://browser.example", "X-Forwarded-For": "192.0.2.1"}
        result = self.client.get("/api/v1/me", headers=headers)
        self.assertEqual(result.json, {"username": "owner"})
        self.assertNotIn("Set-Cookie", result.headers)
        self.assertNotIn("Server", result.headers)
        self.assertEqual(send.call_args.args, ("GET", SERVER + "/api/v1/me"))
        self.assertEqual(send.call_args.kwargs["headers"], {
            "Authorization": "Bearer " + TOKEN, "Prefer": "media=website", "Accept-Encoding": "identity"
        })
        self.assertFalse(send.call_args.kwargs["allow_redirects"])
        self.assertTrue(result.cache_control.no_store)
        send.reset_mock()
        self.assertEqual(self.client.get("/api/v1/me", headers={"X-CSRF-Token": "wrong"}).status_code, 403)
        send.assert_not_called()

    @patch("requests.Session.request")
    def test_explicit_access_never_falls_back_to_a_cookie(self, send):
        send.return_value = upstream(401, {"error": {"message": "Unauthorized"}}, **{"WWW-Authenticate": "Bearer"})
        response = self.client.get("/api/v1/me", headers={**CSRF, "Authorization": "Bearer invalid"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(send.call_args.kwargs["headers"]["Authorization"], "Bearer invalid")
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        self.client.get("/api/v1/me")
        self.assertNotIn("Authorization", send.call_args.kwargs["headers"])
        with self.client.session_transaction() as cookie:
            self.assertEqual(cookie["sid"], TOKEN)

    def test_connections_are_scoped_to_one_page_and_upstream_cookies_are_discarded(self):
        connections = []

        def respond(client, method, url, **kwargs):
            connections.append(client)
            self.assertFalse(client.trust_env)
            self.assertFalse(client.cookies)
            if url.endswith("/me"):
                client.cookies.set("private", "expired")
                return upstream(401, {"error": {"message": "Unauthorized"}})
            self.assertTrue(url.endswith("/info"))
            self.assertNotIn("Authorization", kwargs["headers"])
            return upstream(body={"signup": "closed"})

        with patch("requests.Session.request", respond):
            self.assertEqual(self.client.get("/login").status_code, 200)
            self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(len(connections), 3)
        self.assertIs(connections[0], connections[1])
        self.assertIsNot(connections[1], connections[2])

    @patch("requests.Session.request")
    def test_queries_and_results_pass_through_without_private_headers(self, send):
        send.return_value = upstream(202, {"id": 9}, Location="/api/v1/jobs/9", **{"Retry-After": "2"})
        task = {"kind": "video", "video_id": "11111111111"}
        result = self.client.post("/api/v1/downloads", headers=CSRF, json=task)
        self.assertEqual(result.status_code, 202)
        self.assertEqual(result.location, "/api/v1/jobs/9")
        self.assertEqual(result.headers["Retry-After"], "2")
        self.assertEqual(json.loads(send.call_args.kwargs["data"]), task)
        query = "/api/v1/admin/logs?kind=admin&kind=account&before=42"
        self.client.get(query, headers=CSRF)
        self.assertEqual(send.call_args.args, ("GET", SERVER + query))

    @patch("requests.Session.request")
    def test_media_stream_is_lazy_and_closes_on_an_interrupted_seek(self, send):
        source = Mock(status_code=206, headers={"Content-Type": "video/webm", "Content-Length": "10",
                                              "Content-Range": "bytes 3-12/13", "ETag": '"id"'})
        source.iter_content.return_value = iter((b"first", b"later"))
        send.return_value = source
        headers = {"Range": "bytes=3-", "If-Range": '"id"'}
        link = "/media/11111111111/yt11111111111.webm"
        self.assertEqual(self.app.test_client().get(link).status_code, 401)
        send.assert_not_called()
        with self.client.get(link, headers=headers, buffered=False) as response:
            self.assertTrue(send.call_args.kwargs["stream"])
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.headers["Content-Range"], "bytes 3-12/13")
            self.assertEqual(next(iter(response.response)), b"first")
            for key, value in headers.items():
                self.assertEqual(send.call_args.kwargs["headers"][key], value)
            source.close.assert_not_called()
        source.close.assert_called_once()

    @patch("requests.Session.request", side_effect=requests.Timeout("private network details"))
    def test_outage_is_reported_locally_and_writes_are_never_retried(self, send):
        self.assertEqual(self.client.get("/api/docs").status_code, 200)
        with self.client.get("/static/client.js") as script:
            self.assertEqual(script.status_code, 200)
        send.assert_not_called()
        response = self.client.post("/api/v1/auth/logout", headers=CSRF)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["error"]["code"], "service_unavailable")
        self.assertNotIn("private network details", response.text)
        send.assert_called_once()
        for path in ("/", "/settings", "/playlist", "/login"):
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 503)
                self.assertIn("Server unavailable", page.text)
                self.assertNotIn(TOKEN, page.text)
        with self.client.session_transaction() as cookie:
            self.assertEqual(cookie["sid"], TOKEN)

    @patch("requests.Session.request")
    def test_unexpected_redirects_and_html_are_rejected(self, send):
        for status, headers in ((307, {"Location": "https://other.example/"}), (200, {"Content-Type": "text/html"})):
            with self.subTest(status=status):
                send.reset_mock()
                send.return_value = upstream(status, **headers)
                response = self.client.get("/api/v1/me", headers=CSRF)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("Location", response.headers)
                send.assert_called_once()
                send.return_value.close.assert_called_once()

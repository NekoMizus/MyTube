"""Check the opt-in LAN measurements without contacting a network."""

from contextlib import redirect_stderr
from io import StringIO
import logging
import unittest
from unittest.mock import Mock, patch

from flask import Flask, Response

from api_support import AppTest
import diagnostics
import launcher


class DiagnosticPages(AppTest):
    def test_no_resources_or_timing_on_normal_server(self):
        client = self.app.test_client()
        for path in diagnostics.RESOURCES:
            self.assertEqual(client.get(path).status_code, 404)
        info = client.get("/api/v1/info", headers={"X-MyTube-Probe": "1234abcd"})
        self.assertNotIn("X-MyTube-Request-Id", info.headers)
        self.assertNotIn("Server-Timing", info.headers)

    def test_public_checks_are_read_only_without_affecting_authorization(self):
        diagnostics.instrument(self.app, 5001)
        client = self.app.test_client()
        with redirect_stderr(StringIO()) as log:
            for path in (*diagnostics.RESOURCES, "/diagnostics/"):
                response = client.get(path, buffered=True)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.cache_control.no_store)
                self.assertNotIn("Set-Cookie", response.headers)
                self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
            path = "/diagnostics/download"
            self.assertEqual(len(client.get(path).data), 1_000_000)
            self.assertEqual(client.head(path).data, b"")
            self.assertEqual(client.post(path).status_code, 405)
            self.assertEqual(client.get("/api/v1/me", buffered=True).status_code, 401)
        self.assertIn("OK status=200", log.getvalue())
        self.assertIn("bytes=1000000", log.getvalue())
        self.assertIn("FAILED status=401", log.getvalue())
        self.assertNotIn("INTERRUPTED", log.getvalue())

    def test_probe_id_matches_terminal_and_server_timing(self):
        diagnostics.instrument(self.app, 5001)
        client = self.app.test_client()
        with redirect_stderr(StringIO()) as log, patch("diagnostics.time") as clock:
            clock.monotonic.side_effect = (10, 11.25, 11.5)
            response = client.get("/api/v1/info", buffered=True, headers={"X-MyTube-Probe": "1234abcd"},
                                  environ_overrides={"REMOTE_ADDR": "192.168.50.21"})
        self.assertEqual(response.json["server"], "MyTube")
        self.assertEqual(response.headers["X-MyTube-Request-Id"], "1234abcd")
        self.assertEqual(response.headers["Server-Timing"], "app;dur=1250.0")
        start, end = log.getvalue().splitlines()
        self.assertIn("port=5001 id=1234abcd LAN GET api.info start", start)
        self.assertIn("id=1234abcd LAN GET api.info SLOW status=200 app_ms=1250.0 total_ms=1500.0", end)

    def test_no_request_data_or_exception_text_in_output(self):
        @self.app.get("/example/<name>")
        def example(name):
            raise ValueError("private error")

        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        with patch("backend.app.create_api_app", return_value=self.app), \
                patch.object(logging.getLogger("werkzeug"), "disabled", False), \
                patch.object(self.app.logger, "filters", []), redirect_stderr(StringIO()) as log:
            client = diagnostics.create_app(5001).test_client(use_cookies=False)
            headers = {"Authorization": "Bearer private", "Cookie": "mytube=private", "X-MyTube-Probe": "private!"}
            for path in ("/example/private", "/private", "/api/v1/info"):
                client.get(path + "?ticket=private", headers=headers, buffered=True,
                           environ_overrides={"REMOTE_ADDR": "192.168.50.21"})
            self.assertTrue(logging.getLogger("werkzeug").disabled)
        self.assertIn("GET example FAILED status=500", log.getvalue())
        self.assertNotIn("private", log.getvalue())
        self.assertNotIn("192.168.50.21", log.getvalue())


class TransferTest(unittest.TestCase):
    def test_close_early_reports_partial_transfer_and_closes_source(self):
        app = Flask(__name__)
        closed = Mock()

        @app.get("/movie")
        def movie():
            response = Response(iter((b"one", b"two", b"three")), status=206)
            response.call_on_close(closed)
            return response

        diagnostics.instrument(app, 5000)
        with redirect_stderr(StringIO()) as log:
            with app.test_client().get("/movie") as response:
                self.assertEqual(response.status_code, 206)
                chunks = iter(response.response)
                self.assertEqual(next(chunks), b"one")
                self.assertEqual(next(chunks), b"two")
                closed.assert_not_called()
        closed.assert_called_once()
        self.assertIn("INTERRUPTED status=206", log.getvalue())
        # Only the first chunk was acknowledged by resuming the iterator.
        self.assertIn("bytes=3", log.getvalue())

    def test_truncated_response_and_full_head_response(self):
        app = Flask(__name__)

        @app.get("/short")
        def short():
            response = Response(iter((b"abc",)))
            response.content_length = 4
            return response

        diagnostics.instrument(app, 5000)
        with redirect_stderr(StringIO()) as log:
            client = app.test_client()
            self.assertEqual(client.get("/short").data, b"abc")
            self.assertEqual(client.head("/short").data, b"")
        self.assertIn("GET short INTERRUPTED", log.getvalue())
        self.assertIn("HEAD short OK", log.getvalue())


class LocalChecks(unittest.TestCase):
    def test_log_status_and_recover_after_timeout(self):
        with patch("launcher.HTTPConnection") as connect, redirect_stderr(StringIO()) as log:
            connection = connect.return_value
            reply = Mock(status=200)
            reply.read.side_effect = [b"private", b'{"server":"MyTube","api_version":"v1"}']
            connection.getresponse.side_effect = [TimeoutError("private"), Mock(status=503), reply, reply]
            for _ in range(4):
                launcher.check_local(5000)
            connect.assert_called_with("127.0.0.1", 5000, timeout=2)
            connection.request.assert_called_with("GET", "/api/v1/info")
            self.assertEqual(connection.close.call_count, 4)
        self.assertIn("localhost TIMEOUT", log.getvalue())
        self.assertIn("localhost FAILED status=503", log.getvalue())
        self.assertIn("localhost FAILED JSONDecodeError", log.getvalue())
        self.assertIn("localhost OK", log.getvalue())
        self.assertNotIn("private", log.getvalue())

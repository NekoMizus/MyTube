"""Exercise the local launcher without contacting GitHub or a package index."""

from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import launcher


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(TemporaryDirectory()))
        self.client = self.root / "client"
        self.stack.enter_context(patch.multiple(launcher, ROOT=self.root, CLIENT=self.client))
        self.stack.enter_context(patch("builtins.print"))

    def test_prompt_and_explicit_modes(self):
        with patch.object(sys, "argv", ["start.sh"]):
            for answer, expected in (("", True), ("Yes", True), ("n", False), (EOFError(), False)):
                with patch("builtins.input", side_effect=[answer]):
                    self.assertEqual(launcher.choose_client(launcher.parse_args()), expected)
        with patch("builtins.input", side_effect=AssertionError("unexpected prompt")):
            with patch.object(sys, "argv", ["start.sh", "--client"]):
                self.assertTrue(launcher.choose_client(launcher.parse_args()))
            self.client.mkdir()
            with patch.object(sys, "argv", ["start.sh"]):
                self.assertTrue(launcher.choose_client(launcher.parse_args()))
            with patch.object(sys, "argv", ["start.sh", "--api-only"]):
                self.assertFalse(launcher.choose_client(launcher.parse_args()))

    def test_api_only_never_installs_a_client(self):
        with patch.object(sys, "argv", ["start.sh", "--api-only"]), patch.multiple(
            launcher, prerequisites=Mock(), environment=Mock(return_value="api-python"),
            install_metadata=Mock(), install_client=Mock(), serve=Mock()
        ):
            launcher.main()
            launcher.install_client.assert_not_called()
            launcher.serve.assert_called_once_with("api-python", None, lan=False, diagnostics=False)

    def test_lan_with_each_client_mode(self):
        for options, website in ((["--api-only"], None), (["--client"], "web-python"), ([], "web-python")):
            with self.subTest(options=options), patch.object(sys, "argv", ["start.sh", "--lan", *options]), \
                    patch("builtins.input", return_value="y"), patch.multiple(
                        launcher, prerequisites=Mock(), environment=Mock(return_value="api-python"),
                        install_metadata=Mock(), install_client=Mock(return_value="web-python"), serve=Mock()
                    ):
                launcher.main()
                launcher.serve.assert_called_once_with("api-python", website, lan=True, diagnostics=False)
                self.assertEqual(launcher.install_client.called, bool(website))

    def test_diagnostics_require_lan_and_work_with_api_only(self):
        with patch.object(sys, "argv", ["start.sh", "--diagnostics"]), patch.object(sys, "stderr"):
            with self.assertRaises(SystemExit):
                launcher.parse_args()
        with patch.object(sys, "argv", ["start.sh", "--lan", "--diagnostics", "--api-only"]), patch.multiple(
            launcher, prerequisites=Mock(), environment=Mock(return_value="api-python"),
            install_metadata=Mock(), install_client=Mock(), serve=Mock()
        ):
            launcher.main()
            launcher.install_client.assert_not_called()
            launcher.serve.assert_called_once_with("api-python", None, lan=True, diagnostics=True)

    def test_lan_requires_an_explicit_flag(self):
        with patch.object(sys, "argv", ["start.sh", "--la"]), patch.object(sys, "stderr"):
            with self.assertRaises(SystemExit) as error:
                launcher.parse_args()
            self.assertEqual(error.exception.code, 2)

    def test_lan_port_conflict_prevents_starting_either_service(self):
        with patch("socket.socket") as socket, patch("subprocess.Popen") as spawn:
            socket.return_value.__enter__.return_value.bind.side_effect = [None, OSError("in use")]
            with self.assertRaisesRegex(RuntimeError, "Cannot use port 5000 on 0.0.0.0"):
                launcher.serve("api-python", "web-python", lan=True)
            spawn.assert_not_called()

    @patch.object(launcher, "show_lan_addresses")
    def test_lan_listeners_use_the_same_addresses_as_port_checks(self, show):
        for website in (None, "web-python"):
            ports = [5001, 5000] if website else [5001]
            with self.subTest(website=website), patch("socket.socket") as socket, \
                    patch("subprocess.Popen") as spawn, patch("os.killpg"), patch.object(launcher, "wait_for_api"):
                spawn.return_value.poll.return_value = 1
                with self.assertRaisesRegex(RuntimeError, "stopped"):
                    launcher.serve("api-python", website, lan=True)
                show.assert_called_with(website, diagnostics=False)
                self.assertEqual(socket.return_value.__enter__.return_value.bind.call_args_list,
                                 [call(("0.0.0.0", port)) for port in ports])
                self.assertEqual(spawn.call_count, len(ports))
                for invocation, port in zip(spawn.call_args_list, ports):
                    command = invocation.args[0]
                    self.assertIn("app:create_app", command)
                    self.assertIn("--host=0.0.0.0", command)
                    self.assertIn(f"--port={port}", command)
                    self.assertIn("--no-debugger", command)
                    self.assertIn("--no-reload", command)
                if website:
                    self.assertEqual(spawn.call_args.kwargs["env"]["MYTUBE_API_URL"], "http://127.0.0.1:5001")

    def test_diagnostics_wrap_only_enabled_services_and_stop_checks_on_exit(self):
        for website, ports in ((None, [5001]), ("web-python", [5001, 5000])):
            with self.subTest(website=website), patch("socket.socket"), patch("subprocess.Popen") as spawn, \
                    patch("os.killpg"), patch.object(launcher, "wait_for_api"), \
                    patch.object(launcher, "monitor") as monitor, patch.object(launcher, "show_lan_addresses") as show:
                spawn.return_value.poll.return_value = 1
                with self.assertRaisesRegex(RuntimeError, "stopped"):
                    launcher.serve("api-python", website, lan=True, diagnostics=True)
                show.assert_called_once_with(website, diagnostics=True)
                monitor.assert_called_once_with(ports)
                monitor.return_value.set.assert_called_once()
                self.assertEqual(spawn.call_count, len(ports))
                for invocation, port in zip(spawn.call_args_list, ports):
                    command = invocation.args[0]
                    self.assertIn("flask", command)
                    self.assertEqual(command[command.index("--app") + 1],
                                     ("../" if port == 5000 else "") + f"diagnostics:create_app({port})")
                    self.assertIn(f"--port={port}", command)
                    self.assertIn("--no-debugger", command)
                    self.assertIn("--no-reload", command)
                if website:
                    self.assertEqual(spawn.call_args.kwargs["env"]["MYTUBE_API_URL"], launcher.API)

    def test_lan_addresses_and_fallback_without_ip_command(self):
        with patch("subprocess.check_output") as addresses, patch("builtins.print") as output:
            addresses.return_value = "2: wlan0 inet 192.168.1.2/24\n3: eth0 inet 10.0.0.1/8"
            launcher.show_lan_addresses(False)
            self.assertEqual(output.call_args_list, [
                call("MyTube LAN API: http://192.168.1.2:5001", flush=True),
                call("MyTube LAN API: http://10.0.0.1:5001", flush=True),
            ])
            launcher.show_lan_addresses(True)
            output.assert_any_call("MyTube LAN website: http://192.168.1.2:5000/", flush=True)
            launcher.show_lan_addresses(True, diagnostics=True)
            for port in (5000, 5001):
                output.assert_any_call(f"MyTube LAN diagnostics: http://192.168.1.2:{port}/diagnostics", flush=True)
            output.reset_mock()
            launcher.show_lan_addresses(False, diagnostics=True)
            self.assertNotIn(":5000", str(output.call_args_list))
            addresses.side_effect = FileNotFoundError
            launcher.show_lan_addresses(True)
            self.assertIn("LAN IPv4 address", output.call_args.args[0])
            launcher.show_lan_addresses(False, diagnostics=True)
            self.assertIn(":5001/diagnostics", output.call_args.args[0])

    def test_prerequisites(self):
        with patch("shutil.which", side_effect=lambda name: name != "git"), patch(
            "subprocess.check_output", return_value="v22.0.0"
        ) as version:
            launcher.prerequisites(False)
            with self.assertRaisesRegex(RuntimeError, "--api-only"):
                launcher.prerequisites(True)
            version.return_value = "v20.0.0"
            with self.assertRaisesRegex(RuntimeError, "Node.js 22"):
                launcher.prerequisites(False)

    def test_environment_reused_until_requirements_change(self):
        (self.root / "requirements.txt").write_text("-r backend/requirements.txt")
        requirements = self.root / "backend/requirements.txt"
        requirements.parent.mkdir()
        requirements.write_text("flask")

        def install(command, **kwargs):
            if "venv" in command:
                python = command[-1] / "bin/python"
                python.parent.mkdir(parents=True)
                python.touch()

        with patch("subprocess.run", side_effect=install) as run:
            first = launcher.environment(self.root, "backend")
            self.assertEqual(launcher.environment(self.root, "backend"), first)
            self.assertEqual(run.call_count, 2)
            requirements.write_text("flask\nrequests")
            self.assertNotEqual(launcher.environment(self.root, "backend"), first)
            self.assertTrue(first.is_file())
            self.assertEqual(run.call_count, 4)

    def test_metadata_install_tracks_lockfile(self):
        (self.root / "package.json").write_text("{}")
        lock = self.root / "package-lock.json"
        lock.write_text("{}")
        package = self.root / "node_modules/youtubei.js/package.json"
        package.parent.mkdir(parents=True)
        package.touch()
        with patch("subprocess.run") as run:
            launcher.install_metadata()
            launcher.install_metadata()
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][:3], ["npm", "ci", "--ignore-scripts"])
            lock.write_text('{"version":2}')
            launcher.install_metadata()
            self.assertEqual(run.call_count, 2)

    def test_wait_for_the_local_api_before_starting_the_website(self):
        process = Mock()
        process.poll.return_value = None
        response = Mock(status=200)
        response.read.return_value = b'{"server":"MyTube","api_version":"v1"}'
        with patch.object(launcher, "HTTPConnection") as connect, patch("time.sleep"):
            client = connect.return_value
            client.request.side_effect = [ConnectionRefusedError(), None, None]
            client.getresponse.return_value = response
            launcher.wait_for_api(process)
            self.assertEqual(client.request.call_count, 2)
            client.request.assert_called_with("GET", "/api/v1/info")
            response.read.return_value = b'{"server":"MyTube","api_version":"v2"}'
            with self.assertRaisesRegex(RuntimeError, "Expected MyTube API v1"):
                launcher.wait_for_api(process)
            process.poll.return_value = 1
            with self.assertRaisesRegex(RuntimeError, "stopped during startup"):
                launcher.wait_for_api(process)

    def test_startup_failure_stops_only_the_started_process(self):
        api = Mock(pid=100)
        with patch("socket.socket"), patch("subprocess.Popen", return_value=api) as spawn, \
                patch("os.killpg") as stop, patch.object(launcher, "wait_for_api", side_effect=RuntimeError("down")):
            with self.assertRaisesRegex(RuntimeError, "down"):
                launcher.serve("api-python", "client-python")
            spawn.assert_called_once()
            stop.assert_called_once_with(100, signal.SIGTERM)
            api.wait.assert_called_once()

    def test_client_exit_stops_both_services(self):
        api, web = Mock(pid=100), Mock(pid=101)
        api.poll.return_value = None
        web.poll.return_value = 1
        with patch("socket.socket") as socket, patch("subprocess.Popen", side_effect=[api, web]) as spawn, \
                patch("os.killpg") as stop, patch.object(launcher, "wait_for_api") as ready:
            with self.assertRaisesRegex(RuntimeError, "stopped"):
                launcher.serve("api-python", "client-python")
            ready.assert_called_once_with(api)
            self.assertEqual(socket.return_value.__enter__.return_value.bind.call_args_list,
                             [call(("127.0.0.1", 5001)), call(("127.0.0.1", 5000))])
            for invocation in spawn.call_args_list:
                self.assertNotIn("--host=0.0.0.0", invocation.args[0])
            self.assertEqual(spawn.call_args.kwargs["env"]["MYTUBE_API_URL"], launcher.API)
            self.assertEqual(stop.call_args_list, [call(100, signal.SIGTERM), call(101, signal.SIGTERM)])
            api.wait.assert_called_once()
            web.wait.assert_called_once()


@unittest.skipUnless(shutil.which("git"), "client installation requires Git")
class ClientInstallTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        self.client = self.root / "client"
        self.pin = self.root / "client.version"
        self.origin = self.root / "origin"
        self.origin.mkdir()
        stack.enter_context(patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                                       GIT_ALLOW_PROTOCOL="file"))
        stack.enter_context(patch.multiple(launcher, ROOT=self.root, CLIENT=self.client, REPOSITORY=str(self.origin)))
        self.install = stack.enter_context(patch.object(launcher, "environment", return_value="python"))
        stack.enter_context(patch("builtins.print"))
        launcher.git(self.origin, "init", "--quiet")
        launcher.git(self.origin, "config", "user.name", "Test")
        launcher.git(self.origin, "config", "user.email", "test@example.org")
        (self.origin / ".gitignore").write_text("instance/\n")
        self.first = self.commit("first")
        self.second = self.commit("second")
        self.pin.write_text(self.first + "\n")

    def commit(self, value):
        (self.origin / "app.py").write_text(value)
        launcher.git(self.origin, "add", "app.py", ".gitignore")
        launcher.git(self.origin, "commit", "-qm", value)
        return launcher.git(self.origin, "rev-parse", "HEAD")

    def test_install_exact_pin_offline_restart_and_upgrade(self):
        self.assertEqual(launcher.install_client(), "python")
        self.assertEqual(launcher.git(self.client, "rev-parse", "HEAD"), self.first)
        key = self.client / "instance/website.key"
        key.parent.mkdir()
        key.write_bytes(b"local secret")
        with patch.object(launcher, "checkout", side_effect=AssertionError("unnecessary download")):
            launcher.install_client()
        self.pin.write_text(self.second)
        launcher.install_client()
        self.assertEqual(launcher.git(self.client, "rev-parse", "HEAD"), self.second)
        self.assertEqual((self.client / "app.py").read_text(), "second")
        self.assertEqual(key.read_bytes(), b"local secret")

    def test_failed_install_or_upgrade_keeps_the_working_copy_intact(self):
        failure = subprocess.CalledProcessError(1, "pip")
        self.install.side_effect = failure
        with self.assertRaises(subprocess.CalledProcessError):
            launcher.install_client()
        self.assertFalse(self.client.exists())
        self.assertFalse(list(self.root.glob(".mytube-stage-*")))
        self.install.side_effect = None
        launcher.install_client()
        self.pin.write_text(self.second)
        self.install.side_effect = failure
        with self.assertRaises(subprocess.CalledProcessError):
            launcher.install_client()
        self.assertEqual(launcher.git(self.client, "rev-parse", "HEAD"), self.first)
        self.assertEqual((self.client / "app.py").read_text(), "first")

    def test_refuse_local_edits_and_unrelated_directories(self):
        launcher.install_client()
        self.pin.write_text(self.second)
        app = self.client / "app.py"
        app.write_text("my edits")
        with self.assertRaisesRegex(RuntimeError, "local changes"):
            launcher.install_client()
        self.assertEqual(app.read_text(), "my edits")
        launcher.git(self.client, "remote", "set-url", "origin", "other")
        with self.assertRaisesRegex(RuntimeError, "another repository"):
            launcher.install_client()
        self.client.rename(self.root / "other")
        self.client.mkdir()
        with self.assertRaisesRegex(RuntimeError, "already exists"):
            launcher.install_client()

    def test_reject_branch_names_before_downloading(self):
        self.pin.write_text("main")
        with self.assertRaisesRegex(RuntimeError, "commit ID"):
            launcher.install_client()
        self.assertFalse(self.client.exists())

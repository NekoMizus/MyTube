"""Set up the local MyTube services using only the Python standard library."""

import argparse
from contextlib import suppress
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time

ROOT = Path(__file__).resolve().parent
CLIENT = ROOT / "client"
REPOSITORY = "https://github.com/NekoMizus/MyTube-client.git"
API = "http://127.0.0.1:5001"


def parse_args():
    parser = argparse.ArgumentParser(prog="./start.sh", description="Set up and run MyTube locally.",
                                     allow_abbrev=False)
    parser.add_argument("--lan", action="store_true",
                        help="listen on all IPv4 interfaces for trusted LAN access after local admin setup")
    parser.add_argument("--diagnostics", action="store_true",
                        help="with --lan, log request timings and serve /diagnostics on each running service")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--client", action="store_true", help="install the pinned client and run both services")
    group.add_argument("--api-only", action="store_true", help="run only the API, even if the client is installed")
    args = parser.parse_args()
    if args.diagnostics and not args.lan:
        parser.error("--diagnostics requires --lan")
    return args


def choose_client(args):
    if args.api_only:
        return False
    if args.client or CLIENT.exists():
        return True
    while True:
        try:
            answer = input("Download and run the official MyTube client? [Y/n] ").strip().lower()
        except EOFError:
            return False
        if answer in ("", "y", "yes", "n", "no"):
            return answer in ("", "y", "yes")


def prerequisites(with_client):
    if sys.version_info < (3, 10):
        raise RuntimeError("Install Python 3.10 or newer with venv and pip.")
    tools = ["node", "npm", "ffmpeg", "deno"]
    missing = [name for name in tools if not shutil.which(name)]
    if missing:
        raise RuntimeError("Install the missing system tools: " + ", ".join(missing))
    if with_client and not shutil.which("git"):
        raise RuntimeError("Install Git for the client or run ./start.sh --api-only.")
    version = subprocess.check_output(["node", "--version"], text=True).strip()
    if not re.match(r"v[0-9]+\.", version) or int(version[1:].split(".")[0]) < 22:
        raise RuntimeError("Install Node.js 22 or newer.")


def fingerprint(*paths):
    digest = sha256()
    for path in paths:
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def environment(directory, service):
    # Keep a working environment available if installing a new revision fails.
    requirements = directory / "requirements.txt"
    key = fingerprint(requirements, directory / service / "requirements.txt")
    folder = ROOT / ".mytube" / f"{service}-{sys.implementation.cache_tag}-{key[:16]}"
    python = folder / "bin/python"
    ready = folder / ".installed"
    if not python.is_file() or not ready.is_file():
        print(f"Installing {service} dependencies...", flush=True)
        subprocess.run([sys.executable, "-m", "venv", folder], check=True)
        subprocess.run([python, "-m", "pip", "install", "--disable-pip-version-check", "-r", requirements],
                       cwd=directory, check=True)
        ready.touch()
    return python


def install_metadata():
    key = fingerprint(ROOT / "package.json", ROOT / "package-lock.json")
    modules = ROOT / "node_modules"
    stamp = modules / ".mytube-installed"
    if stamp.is_file() and stamp.read_text() == key and (modules / "youtubei.js/package.json").is_file():
        return
    subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=ROOT, check=True)
    stamp.write_text(key)


def git(directory, *args):
    return subprocess.check_output(["git", "-C", directory, *args], text=True).strip()


def checkout(directory, pin):
    print(f"Downloading MyTube-client {pin[:12]}...", flush=True)
    git(directory, "fetch", "--quiet", "--depth=1", "--no-tags", REPOSITORY, pin)
    git(directory, "checkout", "--quiet", "--detach", "--no-overwrite-ignore", pin)
    if git(directory, "rev-parse", "HEAD") != pin:
        raise RuntimeError("The downloaded client does not match client.version.")


def install_client():
    pin = (ROOT / "client.version").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40}", pin):
        raise RuntimeError("Expected a full Git commit ID in client.version.")
    if CLIENT.is_symlink():
        raise RuntimeError("Move the client/ symlink aside before installation.")
    if not CLIENT.exists():
        with TemporaryDirectory(dir=ROOT, prefix=".mytube-stage-") as tmp:
            staged = Path(tmp) / "client"
            staged.mkdir()
            git(staged, "init", "--quiet")
            git(staged, "remote", "add", "origin", REPOSITORY)
            checkout(staged, pin)
            python = environment(staged, "website")
            staged.rename(CLIENT)
            return python
    if not (CLIENT / ".git").is_dir():
        raise RuntimeError("client/ already exists and is not a standalone Git checkout. Move it aside first.")
    origin = git(CLIENT, "config", "--get", "remote.origin.url")
    if origin.removesuffix(".git") not in (REPOSITORY.removesuffix(".git"), "git@github.com:NekoMizus/MyTube-client"):
        raise RuntimeError("The existing client/ belongs to another repository. Move it aside first.")
    if git(CLIENT, "status", "--porcelain"):
        raise RuntimeError("Save local changes in client/ before using the pinned version.")
    if git(CLIENT, "rev-parse", "HEAD") == pin:
        return environment(CLIENT, "website")
    checkout(CLIENT, pin)
    try:
        return environment(CLIENT, "website")
    except BaseException:
        git(CLIENT, "checkout", "--quiet", "--no-overwrite-ignore", "-")
        raise


def wait_for_api(process):
    # The first library scan can take minutes on a large or remote disk.
    notice = time.monotonic() + 10
    while process.poll() is None:
        if notice and time.monotonic() >= notice:
            print("Waiting for MyTube to finish starting the library...", flush=True)
            notice = None
        connection = HTTPConnection("127.0.0.1", 5001, timeout=1)
        try:
            connection.request("GET", "/api/v1/info")
            response = connection.getresponse()
            info = json.load(response) if response.status == 200 else None
            if isinstance(info, dict) and info.get("server") == "MyTube" and info.get("api_version") == "v1":
                return
            raise RuntimeError(f"Expected MyTube API v1 at {API}/api/v1/info.")
        except ValueError as error:
            raise RuntimeError(f"Invalid server information from {API}/api/v1/info.") from error
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(0.2)
    raise RuntimeError("The API stopped during startup.")


def diagnostic_log(port, message):
    stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    print(f"{stamp} port={port} {message}", file=sys.stderr, flush=True)


def check_local(port):
    start = time.monotonic()
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/v1/info")
        response = connection.getresponse()
        info = json.loads(response.read(4096)) if response.status == 200 else None
        valid = isinstance(info, dict) and info.get("server") == "MyTube" and info.get("api_version") == "v1"
        result = "OK" if valid else f"FAILED status={response.status}"
    except TimeoutError:
        result = "TIMEOUT"
    except (OSError, HTTPException, ValueError) as error:
        result = f"FAILED {type(error).__name__}"
    finally:
        connection.close()
    elapsed = (time.monotonic() - start) * 1000
    if result == "OK" and elapsed >= 1000:
        result = "SLOW"
    diagnostic_log(port, f"localhost {result} total_ms={elapsed:.1f}")


def monitor(ports):
    # Probe independently so a stalled service can't delay checks on the other.
    stop = Event()

    def watch(port):
        delay = 5
        while not stop.wait(delay):
            start = time.monotonic()
            check_local(port)
            delay = max(0, 5 - (time.monotonic() - start))

    for port in ports:
        Thread(target=watch, args=(port,), daemon=True).start()
    return stop


def show_lan_addresses(website, *, diagnostics=False):
    # On Linux, list all interfaces so a phone can connect even without a default route.
    try:
        output = subprocess.check_output(["ip", "-4", "-o", "address", "show", "scope", "global"],
                                         stderr=subprocess.DEVNULL, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        output = ""
    addresses = re.findall(r"\binet ([0-9.]+)/", output)
    if not addresses:
        print("On another device, use this computer's LAN IPv4 address with API port 5001.", flush=True)
        if diagnostics:
            print("Open http://<LAN-IP>:5001/diagnostics" +
                  (" or http://<LAN-IP>:5000/diagnostics" if website else ""), flush=True)
    for address in addresses:
        print(f"MyTube LAN API: http://{address}:5001", flush=True)
        if website:
            print(f"MyTube LAN website: http://{address}:5000/", flush=True)
        if diagnostics:
            print(f"MyTube LAN diagnostics: http://{address}:5001/diagnostics", flush=True)
            if website:
                print(f"MyTube LAN diagnostics: http://{address}:5000/diagnostics", flush=True)


def serve(backend, website, *, lan=False, diagnostics=False):
    host = "0.0.0.0" if lan else "127.0.0.1"
    ports = [5001, 5000] if website else [5001]
    for port in ports:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
            except OSError as error:
                raise RuntimeError(f"Cannot use port {port} on {host}. {error}") from error

    def start(python, directory, port, **settings):
        env = dict(os.environ, **settings)
        command = [python, "-E", "app.py"]
        if lan:
            # Both repositories export app:create_app. Keep their standalone defaults local.
            env["FLASK_SKIP_DOTENV"] = "1"
            factory = "app:create_app"
            if diagnostics:
                factory = os.path.relpath(ROOT / "diagnostics", directory) + f":create_app({port})"
            command = [python, "-E", "-m", "flask", "--app", factory, "--no-debug", "run",
                       f"--host={host}", f"--port={port}", "--no-reload", "--no-debugger"]
        return subprocess.Popen(command, cwd=directory, env=env, start_new_session=True)

    if lan:
        print("LAN mode uses unencrypted HTTP on all IPv4 interfaces. Only use it on a trusted "
              "network after creating the first administrator locally.", flush=True)
    processes = []
    checks = None
    try:
        api = start(backend, ROOT, 5001)
        processes.append(api)
        wait_for_api(api)
        print(f"MyTube API: {API}/api/v1/info", flush=True)
        if website:
            processes.append(start(website, CLIENT, 5000, MYTUBE_API_URL=API))
            print("MyTube website: http://127.0.0.1:5000/", flush=True)
        if lan:
            show_lan_addresses(website, diagnostics=diagnostics)
            if diagnostics:
                checks = monitor(ports)
        while all(process.poll() is None for process in processes):
            time.sleep(0.25)
        raise RuntimeError("A MyTube service stopped. Check the server output above.")
    finally:
        if checks is not None:
            checks.set()
        # Each service owns a process group, including any active download tools.
        for process in processes:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()


def main():
    args = parse_args()
    with_client = choose_client(args)
    prerequisites(with_client)
    backend = environment(ROOT, "backend")
    install_metadata()
    website = None
    if with_client:
        try:
            website = install_client()
        except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
            raise RuntimeError(f"Client setup failed. {error}\nRun ./start.sh --api-only to start without it.") from error
    serve(backend, website, lan=args.lan, diagnostics=args.diagnostics)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f"MyTube: {error}")

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.app import create_api_app

ROOT = "/api/v1"
CHANNEL = "UC" + "a" * 22
THUMB = "https://i.ytimg.com/vi/11111111111/thumb.jpg"
PASSWORD = "test password 123"


def credentials(name, password=PASSWORD):
    return {"username": name, "password": password, "confirm": password}


def entry(key="11111111111", title="Demo"):
    return {"id": key, "title": title, "duration": 47, "view_count": 1200,
            "timestamp": 1704000000, "thumbnails": [{"url": THUMB}],
            "url": "private", "formats": [{"url": "private"}], "comments": [{"text": "private"}]}


class AppTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "videos"
        self.root.mkdir()
        self.db_path = self.root.parent / "accounts.sqlite3"
        self.app = create_api_app({"TESTING": True, "NODE": None, "VIDEOS": self.root,
                                   "DOWNLOADER_COOKIES": self.root.parent / ".mytube/cookies.txt",
                                   "STAGING": self.root.parent, "DATABASE": self.db_path})


class SessionTest(AppTest):
    def setUp(self):
        super().setUp()
        self.remote = self.app.test_client(use_cookies=False)
        self.headers = {}
        self.owner = self.register("owner", "setup")
        self.headers = self.owner

    def send(self, path, data=None, method="POST", headers=None):
        return self.remote.open(ROOT + path, method=method, json=data,
                                headers=self.headers if headers is None else headers)

    def get(self, path, headers=None):
        return self.send(path, method="GET", headers=headers)

    def register(self, name, mode, **fields):
        response = self.send("/auth/signup", {**credentials(name), "mode": mode, **fields}, headers={})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn("Set-Cookie", response.headers)
        return {"Authorization": "Bearer " + response.json["token"]}

    def member(self):
        data = {"signup": "open", "default_category": 1}
        self.assertEqual(self.send("/admin/signups", data, "PUT", self.owner).status_code, 204)
        return self.register("member", "open")

    def login(self, name, password=PASSWORD):
        return self.send("/auth/login", {"username": name, "password": password}, headers={})

    def token(self, scopes=(), headers=None):
        result = self.send("/me/tokens", {"name": "TV", "days": 1, "scopes": list(scopes)}, headers=headers)
        self.assertEqual(result.status_code, 201)
        return {"Authorization": "Bearer " + result.json["token"]}

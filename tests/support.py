from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from app import create_app

PASSWORD = "test password 123"


def credentials(name, password=PASSWORD):
    return {"username": name, "password": password, "confirm": password}


def csrf(client, page="/settings"):
    response = client.get(page)
    token = re.search(rb'name="csrf" value="([^"]+)"', response.data)
    if not token:
        raise AssertionError(f"No form token on {page} ({response.status_code})")
    return token[1].decode()


def signup(client, name, mode, **fields):
    data = {**credentials(name), "mode": mode, "csrf": csrf(client, "/signup"), **fields}
    return client.post("/signup", data=data)


def login(client, name, password=PASSWORD):
    return client.post("/login", data={**credentials(name, password), "csrf": csrf(client, "/login")})


def post(client, url, **fields):
    return client.post(url, data={"csrf": csrf(client), **fields})


class AppTest(unittest.TestCase):
    factory = staticmethod(create_app)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "videos"
        self.root.mkdir()
        self.db_path = self.root.parent / "accounts.sqlite3"
        self.app = self.factory({"TESTING": True, "NODE": None, "VIDEOS": self.root,
                                 "STAGING": self.root.parent, "DATABASE": self.db_path})
        self.client = self.app.test_client()


class SignedInTest(AppTest):
    def setUp(self):
        super().setUp()
        self.assertEqual(signup(self.client, "owner", "setup").status_code, 302)
        self.token = csrf(self.client)

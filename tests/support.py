from functools import cached_property
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit

from backend.app import create_api_app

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


def website_for(api):
    """Exercise both HTTP interfaces with isolated Flask contexts and no network."""
    from website.app import create_app as create_website

    def transport(method, url, headers, body, stream):
        resource = urlsplit(url)
        return api.test_client(use_cookies=False).open(resource.path, query_string=resource.query,
                                                        method=method, headers=headers, data=body)

    web = create_website({"TESTING": True, "API_URL": "http://127.0.0.1:5001", "SECRET_KEY": "test-website-key"})
    web.extensions["api_transport"] = transport
    return web


class AppTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "videos"
        self.root.mkdir()
        self.db_path = self.root.parent / "accounts.sqlite3"
        self.app = create_api_app({"TESTING": True, "NODE": None, "VIDEOS": self.root,
                                   "STAGING": self.root.parent, "DATABASE": self.db_path})

    @cached_property
    def web(self):
        return website_for(self.app)

    @cached_property
    def client(self):
        return self.web.test_client()


class SignedInTest(AppTest):
    def setUp(self):
        super().setUp()
        self.assertEqual(signup(self.client, "owner", "setup").status_code, 302)
        self.token = csrf(self.client)

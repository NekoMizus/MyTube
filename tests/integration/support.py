from functools import cached_property
import re
from unittest.mock import patch
from urllib.parse import urlsplit

from api_support import AppTest as ApiTest, PASSWORD, credentials
from website.app import create_app as create_website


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

    def transport(method, url, headers, body, stream):
        resource = urlsplit(url)
        return api.test_client(use_cookies=False).open(resource.path, query_string=resource.query,
                                                        method=method, headers=headers, data=body)

    web = create_website({"TESTING": True, "API_URL": "http://127.0.0.1:5001", "SECRET_KEY": "test-website-key"})
    web.extensions["api_transport"] = transport
    return web


class AppTest(ApiTest):
    def setUp(self):
        super().setUp()
        # Simulated downloads should finish within the browser's polling budget.
        delay = patch("backend.jobs.wait_for_source")
        delay.start()
        self.addCleanup(delay.stop)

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

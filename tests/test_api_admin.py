import re

from backend.accounts import PERMISSIONS
from support import PASSWORD, credentials
from test_api_sessions import ROOT, SessionTest


class AdministrationTest(SessionTest):
    def policy(self, signup, category=1):
        data = {"signup": signup, "default_category": category}
        self.assertEqual(self.send("/admin/signups", data, "PUT").status_code, 204)
        self.assertEqual(self.get("/info", {}).json["signup"], signup)

    def test_every_admin_resource_requires_an_administrator_session(self):
        for headers in (self.member(), self.token(["downloads:write"])):
            for rule in self.app.url_map.iter_rules():
                if not rule.rule.startswith(ROOT + "/admin/"):
                    continue
                path = re.sub(r"<[^>]+>", "1", rule.rule.removeprefix(ROOT))
                for method in rule.methods - {"HEAD", "OPTIONS"}:
                    with self.subTest(path=path, method=method):
                        result = self.send(path, method=method, headers=headers)
                        self.assertEqual(result.status_code, 403)
                        self.assertEqual(result.json["error"]["code"], "forbidden")

    def test_approval_and_rejection(self):
        signup = self.get("/admin/signups").json
        self.assertEqual(set(signup), {"signup", "default_category", "modes"})
        self.assertIn("approval", signup["modes"])
        self.policy("approval")
        for name in ("accept", "reject"):
            result = self.send("/auth/signup", {**credentials(name), "mode": "approval"}, headers={})
            self.assertEqual(result.status_code, 202)
        requests = self.get("/admin/requests?limit=1").json
        self.assertTrue(requests["pagination"]["more"])
        entry = requests["items"][0]
        self.assertEqual(set(entry), {"id", "username", "created"})
        path = f"/admin/requests/{entry['id']}"
        self.policy("closed")
        self.assertEqual(self.send(path, {"decision": "approve"}).status_code, 403)
        self.policy("approval")
        self.assertEqual(self.send(path, {"decision": "approve"}).status_code, 204)
        self.assertEqual(self.send(path, {"decision": "approve"}).status_code, 404)
        self.assertEqual(self.login("accept").status_code, 200)
        reject = self.get("/admin/requests").json["items"][0]
        self.assertEqual(self.send(f"/admin/requests/{reject['id']}", {"decision": "reject"}).status_code, 204)
        self.assertEqual(self.get("/admin/requests").json["items"], [])
        self.assertEqual(self.login("reject").status_code, 401)

    def test_invites_are_single_use_and_not_logged(self):
        self.assertEqual(self.send("/admin/invites").status_code, 403)
        self.policy("invite")
        invite = self.send("/admin/invites").json
        listed = self.get("/admin/invites").json["items"]
        self.assertEqual(listed, [{"id": invite["id"], "expires": invite["expires"]}])
        self.register("guest", "invite", invite=invite["code"])
        data = dict(credentials("reuse"), mode="invite", invite=invite["code"])
        self.assertEqual(self.send("/auth/signup", data, headers={}).status_code, 400)
        other = self.send("/admin/invites").json
        self.assertEqual(self.send(f"/admin/invites/{other['id']}", method="DELETE").status_code, 204)
        self.assertEqual(self.get("/admin/invites").json["items"], [])
        logs = self.get("/admin/logs")
        for secret in (PASSWORD, invite["code"], other["code"], self.owner["Authorization"].split()[1]):
            self.assertNotIn(secret, logs.text)
        events = self.get("/admin/logs?kind=admin&actor=1&limit=2").json
        self.assertEqual(len(events["items"]), 2)
        self.assertEqual(events["before"], events["items"][-1]["id"])
        older = self.get(f"/admin/logs?kind=admin&actor=1&before={events['before']}").json
        self.assertTrue(older["items"])
        for event in older["items"]:
            self.assertLess(event["id"], events["before"])
            self.assertEqual(event["user_id"], 1)
            self.assertEqual(event["kind"], "admin")

    def test_category_and_individual_permissions_affect_existing_sessions(self):
        categories = self.get("/admin/categories").json
        self.assertEqual(set(categories["permissions"]), set(PERMISSIONS))
        permissions = {key: key == "watch" for key in PERMISSIONS}
        group = {"name": "Viewers", "permissions": permissions}
        created = self.send("/admin/categories", group)
        self.assertEqual(created.status_code, 201)
        key = created.json["id"]
        category = f"/admin/categories/{key}"
        self.assertEqual(self.send("/admin/categories", group).status_code, 400)
        user = self.send("/admin/users", dict(credentials("viewer"), category_id=key))
        self.assertEqual(user.status_code, 201)
        self.assertEqual(self.remote.get(user.location, headers=self.owner).json, user.json)
        self.assertNotIn("password", user.text)
        self.assertFalse(user.json["admin"])
        self.assertTrue(self.get("/admin/users").json["items"][0]["admin"])
        viewer = {"Authorization": "Bearer " + self.login("viewer").json["token"]}
        path = f"/admin/users/{user.json['id']}"
        self.assertEqual(self.get("/me", viewer).json["permissions"], ["watch"])
        self.assertEqual(self.send(category, method="DELETE").status_code, 400)
        self.assertEqual(self.send(path, {"overrides": {"download": "allow"}}, "PATCH").status_code, 204)
        self.assertIn("download", self.get("/me", viewer).json["permissions"])
        permissions["watch"] = False
        self.assertEqual(self.send(category, group, "PUT").status_code, 204)
        self.assertEqual(self.get("/videos", viewer).status_code, 403)
        self.assertEqual(self.send(path, {"overrides": {"watch": "allow"}}, "PATCH").status_code, 204)
        self.assertEqual(self.get("/videos", viewer).status_code, 200)
        self.assertEqual(self.get(path).json["overrides"]["download"], "allow")
        self.assertEqual(self.send(path, {"category_id": 1}, "PATCH").status_code, 204)
        self.assertEqual(self.send(category, method="DELETE").status_code, 204)
        self.assertEqual(self.send("/admin/custom-css", {"enabled": False}, "PUT").status_code, 204)
        self.assertFalse(self.get("/admin/categories").json["custom_css"])

    def test_protected_and_invalid_changes(self):
        self.member()
        self.assertEqual(self.send("/admin/users/1", {"category_id": 1}, "PATCH").status_code, 403)
        self.assertEqual(self.send("/admin/categories/1", method="DELETE").status_code, 400)
        for data in ({}, {"overrides": {}}, {"overrides": {"watch": []}}, {"category_id": True},
                     {"category_id": 2**63}, {"overrides": {"admin": "allow"}}, {"admin": True}):
            self.assertEqual(self.send("/admin/users/2", data, "PATCH").status_code, 400)
        self.assertEqual(self.send("/admin/categories", {"name": "Oops", "permissions": {}}).status_code, 400)
        self.assertEqual(self.send("/admin/custom-css", {"enabled": 1}, "PUT").status_code, 400)
        self.assertEqual(self.get("/admin/users/999999999999999999999").status_code, 404)
        for query in ("actor=-1", "before=9223372036854775808", "kind=unknown", "limit=101"):
            self.assertEqual(self.get("/admin/logs?" + query).status_code, 400)

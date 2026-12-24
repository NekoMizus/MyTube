"""Optional OpenAPI check over real v1 integration requests. See docs/api.md."""

import re
import unittest

from flask import Flask, request, request_finished
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate

from src.api.common import api


class Contract:
    def __init__(self):
        # Get the served document without opening the configured library.
        app = Flask(__name__)
        app.register_blueprint(api)
        spec = app.test_client().get("/api/v1/openapi.json").get_json()
        validate(spec)
        self.components = spec["components"]
        self.operations = {(method, path): operation for path, routes in spec["paths"].items()
                           for method, operation in routes.items()}
        self.pending = set(self.operations)
        self.checked = 0
        for key, operation in self.operations.items():
            if "requestBody" in operation:
                content = operation["requestBody"]["content"]["application/json"]
                self.check(key, "example", content["example"], content["schema"])

    def check(self, key, part, value, schema):
        validator = Draft202012Validator(dict(schema, components=self.components))
        error = next(validator.iter_errors(value), None)
        if error:
            # Failed requests can contain credentials. Only print the field and constraint.
            raise AssertionError(f"{key} {part} {error.json_path} violates {error.validator}")
        self.checked += 1

    def capture(self, sender, response, **kwargs):
        if (request.blueprint != "api" or request.endpoint in ("api.specification", "api.docs")
                or not request.url_rule or request.method == "OPTIONS"):
            return
        path = re.sub(r"<(?:int:)?(\w+)>", r"{\1}", request.url_rule.rule.removeprefix("/api/v1"))
        method = request.method.lower()
        key = ("get" if method == "head" and request.endpoint != "api.media" else method, path)
        operation = self.operations[key]
        status = response.status_code
        if status < 400:
            if sender.config["API_ONLY"]:
                self.pending.discard(key)
            if "requestBody" in operation:
                schema = operation["requestBody"]["content"]["application/json"]["schema"]
                self.check(key, "request", request.get_json(), schema)
        responses = operation["responses"]
        result = responses[str(status)] if status < 400 else responses.get(str(status), responses["default"])
        if request.endpoint == "api.media" and (method == "head" or status < 400):
            return  # Verify the documented status above. Check bytes and headers in test_api.py.
        if "content" in result:
            if not response.is_json:
                raise AssertionError(f"{key} returned {response.mimetype} on {status}")
            self.check(key, status, response.get_json(), result["content"]["application/json"]["schema"])
        elif response.get_data():
            raise AssertionError(f"{key} returned unexpected content on {status}")


if __name__ == "__main__":
    contract = Contract()
    with request_finished.connected_to(contract.capture):
        suite = unittest.defaultTestLoader.discover("tests", pattern="test_api*.py")
        result = unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    if contract.pending:
        raise SystemExit(f"Add successful API-only requests for {sorted(contract.pending)}")
    print(f"Checked {len(contract.operations)} standalone operations and {contract.checked} JSON payloads.")

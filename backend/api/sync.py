"""Account-private sync. Scoped app credentials never grant access."""

import re

from flask import abort, request

from ..sync import enable_sync, erase_sync, read_sync, update_sync
from .common import account, api, body, number, strings


@api.get("/v1/me/sync")
@account
def sync_items():
    since = request.args.get("since")
    if since is not None and not re.fullmatch("[0-9a-f]{32}", since):
        abort(400)
    result = read_sync(number("after", 0, 2**63 - 1), since)
    return result if result is not None else ("", 204)


@api.put("/v1/me/sync")
@account
def start_sync():
    if body("enabled").get("enabled") is not True:
        abort(400)
    return enable_sync()


@api.patch("/v1/me/sync")
@account
def sync_changes():
    request.max_content_length = 524_288
    data = body("generation", "changes", "merge", "batch", required=("generation", "changes"))
    if not isinstance(data["generation"], str) or ("batch" in data and not isinstance(data["batch"], str)):
        abort(400)
    return update_sync(data["generation"], data["changes"], data.get("merge", False), data.get("batch"))


@api.delete("/v1/me/sync")
@account
def remove_sync():
    erase_sync(strings("generation")["generation"])
    return "", 204

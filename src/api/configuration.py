"""Server configuration available only to full administrator sessions."""

from flask import abort, request

from ..jobs import WINDOWS, limit_targets, set_limits
from ..storage import PURPOSES, add_location, assign_location, remove_location, storage_settings
from .common import admin_only, api, body, page, strings


@api.get("/v1/admin/storage")
@admin_only
def storage():
    locations, rules = storage_settings()
    return {"locations": [dict(row) for row in locations], "rules": rules, "purposes": PURPOSES}


@api.post("/v1/admin/storage")
@admin_only
def add_storage():
    data = strings("label", "path")
    return {"id": add_location(data["label"], data["path"])}, 201


@api.delete("/v1/admin/storage/<int:storage_id>")
@admin_only
def delete_storage(storage_id):
    remove_location(storage_id)
    return "", 204


@api.put("/v1/admin/storage/rules")
@admin_only
def storage_rule():
    data = body("id", "purpose", "topic", required=("id", "purpose"))
    assign_location(data["id"], data["purpose"], data.get("topic", ""))
    return "", 204


@api.get("/v1/admin/limits")
@admin_only
def limits():
    target = request.args.get("target", "category")
    return {**page(limit_targets(target)), "target": target, "windows": WINDOWS}


@api.put("/v1/admin/limits")
@admin_only
def set_download_limits():
    data = body("category_id", "user_id", *WINDOWS, required=WINDOWS)
    if ("user_id" in data) == ("category_id" in data):
        abort(400)
    set_limits(data.get("user_id"), data.get("category_id"), data)
    return "", 204

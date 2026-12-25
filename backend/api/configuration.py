"""Server configuration available only to full administrator sessions."""

from dataclasses import asdict

from flask import abort, request

from ..accounts import FormError
from ..downloader import CONFIGS, overrides, save_options
from ..downloader_cookies import cookie_path, save_cookies
from ..jobs import WINDOWS, limit_targets, set_limits
from ..providers import PROVIDERS, preferred, set_preferred
from ..relocation import check_destination, storage_options, targets
from ..storage import PURPOSES, add_location, assign_location, remove_location, storage_settings
from ..youniverse import FILES, request_import
from .common import admin_only, api, body, error, page, strings, video_ids
from .downloads import queue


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


@api.get("/v1/admin/storage/<scope>/<target>")
@admin_only
def storage_choices(scope, target):
    return storage_options(scope, target)


@api.post("/v1/admin/storage/selection/options")
@admin_only
def selection_choices():
    request.max_content_length = 1_048_576
    return storage_options("selection", video_ids(body("video_ids").get("video_ids")))


@api.post("/v1/admin/storage/selection")
@admin_only
def set_selection_storage():
    request.max_content_length = 1_048_576
    data = body("id", "video_ids", required=("id", "video_ids"))
    check_destination(data["id"])
    keys = sorted(set(video_ids(data["video_ids"])))
    return queue("storage", scope="selection", target=keys, location=data["id"])


@api.post("/v1/admin/storage/<scope>/<target>")
@admin_only
def set_storage(scope, target):
    location = body("id", required=("id",))["id"]
    check_destination(location)
    if not targets(scope, target):
        raise FormError("There are no videos to assign yet.")
    return queue("storage", scope=scope, target=target, location=location)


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


@api.get("/v1/admin/sources")
@admin_only
def sources():
    return {"provider": preferred(), "providers": PROVIDERS, "datasets": list(FILES)}


@api.put("/v1/admin/sources")
@admin_only
def change_provider():
    set_preferred(strings("provider")["provider"])
    return "", 204


@api.get("/v1/admin/downloader")
@admin_only
def downloader():
    configs = {}
    for kind, profile in CONFIGS.items():
        values, inherited = overrides(kind)
        configs[kind] = {**asdict(profile), "values": values, "inherited": inherited}
    return {"configs": configs, "has_cookies": cookie_path().is_file()}


@api.put("/v1/admin/downloader/cookies")
@admin_only
def upload_cookies():
    request.max_content_length = 1_048_576
    contents = strings("contents")["contents"]
    try:
        save_cookies(contents)
    except OSError:
        return error(500, "Could not save the downloader cookie file.")
    return "", 204


@api.delete("/v1/admin/downloader/cookies")
@admin_only
def remove_cookies():
    try:
        cookie_path().unlink(missing_ok=True)
    except OSError:
        return error(500, "Could not remove the downloader cookie file.")
    return "", 204


@api.patch("/v1/admin/downloader/<config>")
@admin_only
def configure_downloader(config):
    if config not in CONFIGS:
        abort(404)
    changes = body(*CONFIGS[config].options)
    if not changes or any(value is not None and (not isinstance(value, str) or not value)
                          for value in changes.values()):
        abort(400)
    save_options(config, changes)
    return "", 204


@api.post("/v1/admin/youniverse")
@admin_only
def import_metadata():
    data = body("dataset", "limit", "entire", required=("dataset", "limit"))
    return request_import(data["dataset"], data["limit"], data.get("entire", False), queue)

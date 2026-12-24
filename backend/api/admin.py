"""Full administrator sessions only. Never return hashes, credentials or settings secrets."""

from flask import abort, request, url_for

from .. import administration as manage
from ..accounts import PERMISSIONS, create_account, database, settings
from ..events import KINDS
from .common import admin_only, api, body, number, page, strings


def category_value(value):
    if type(value) is not int or not 0 < value < 10**18:
        abort(400)
    return str(value)


@api.get("/v1/admin/signups")
@admin_only
def signups():
    policy = settings()
    return {"signup": policy["signup"], "default_category": policy["default_category"],
            "modes": {key: {"name": name, "description": desc, "icon": icon}
                      for key, (name, desc, icon) in manage.MODES.items()}}


@api.put("/v1/admin/signups")
@admin_only
def set_signups():
    fields = ("signup", "default_category")
    data = body(*fields, required=fields)
    manage.save_signups(data["signup"], category_value(data["default_category"]))
    return "", 204


@api.get("/v1/admin/invites")
@admin_only
def invites():
    return page(manage.active_invites())


@api.post("/v1/admin/invites")
@admin_only
def invite():
    return manage.create_invite(), 201


@api.delete("/v1/admin/invites/<int:invite_id>")
@admin_only
def revoke_invite(invite_id):
    manage.revoke_invite(invite_id)
    return "", 204


@api.get("/v1/admin/requests")
@admin_only
def requests():
    return {**page(manage.pending_requests()), "total": database().execute("SELECT count(*) FROM requests").fetchone()[0]}


@api.post("/v1/admin/requests/<int:request_id>")
@admin_only
def decide_request(request_id):
    manage.decide_request(request_id, strings("decision")["decision"])
    return "", 204


def user_data(row):
    result = {key: row[key] for key in ("id", "username", "category_id", "category")}
    choices = {value: name for name, value in manage.OVERRIDES.items()}
    return {**result, "admin": row["id"] == 1, "overrides": {key: choices[row[key]] for key in PERMISSIONS}}


@api.get("/v1/admin/users")
@admin_only
def users():
    return page(manage.members(), user_data)


@api.get("/v1/admin/users/<int:user_id>")
@admin_only
def user(user_id):
    return user_data(manage.member(user_id))


@api.post("/v1/admin/users")
@admin_only
def new_user():
    fields = ("username", "password", "confirm", "category_id")
    data = body(*fields, required=fields)
    data["category"] = category_value(data.pop("category_id"))
    if not all(isinstance(v, str) for v in data.values()):
        abort(400)
    uid = create_account(data, by_admin=True)
    return user(uid), 201, {"Location": url_for(".user", user_id=uid)}


@api.patch("/v1/admin/users/<int:user_id>")
@admin_only
def edit_user(user_id):
    data = body("category_id", "overrides")
    overrides = data.get("overrides", {})
    if not isinstance(overrides, dict) or not overrides and "category_id" not in data:
        abort(400)
    category = category_value(data["category_id"]) if "category_id" in data else None
    manage.update_member(user_id, category, overrides)
    return "", 204


@api.get("/v1/admin/categories")
@admin_only
def categories():
    def category(row):
        return {"id": row["id"], "name": row["name"], "members": row["members"],
                "permissions": {key: bool(row[key]) for key in PERMISSIONS}}

    return {**page(manage.categories(), category), "custom_css": bool(settings()["custom_css"]),
            "permissions": {key: {"label": label, "description": desc} for key, (label, desc) in PERMISSIONS.items()}}


def save_category(key=None):
    data = body("name", "permissions", required=("name", "permissions"))
    values = data["permissions"]
    if (not isinstance(data["name"], str) or not isinstance(values, dict) or values.keys() != PERMISSIONS.keys()
            or not all(isinstance(v, bool) for v in values.values())):
        abort(400)
    return manage.save_category(key, data["name"], values)


@api.post("/v1/admin/categories")
@admin_only
def new_category():
    return {"id": save_category()}, 201


@api.put("/v1/admin/categories/<int:category_id>")
@admin_only
def edit_category(category_id):
    save_category(category_id)
    return "", 204


@api.delete("/v1/admin/categories/<int:category_id>")
@admin_only
def delete_category(category_id):
    manage.delete_category(category_id)
    return "", 204


@api.put("/v1/admin/custom-css")
@admin_only
def css_policy():
    enabled = body("enabled", required=("enabled",))["enabled"]
    if not isinstance(enabled, bool):
        abort(400)
    manage.save_css_policy(enabled)
    return "", 204


@api.get("/v1/admin/logs")
@admin_only
def logs():
    selected = set(request.args.getlist("kind")) if "kind" in request.args else set(KINDS)
    if selected - KINDS.keys():
        abort(400)
    before = number("before", 0, 2**63 - 1, 1) if "before" in request.args else None
    actor = number("actor", 0, 2**63 - 1, 1) if "actor" in request.args else None
    limit = number("limit", 100, 100, 1)
    rows = manage.activity(selected, actor, before, limit)
    return {"items": [dict(row) for row in rows[:limit]], "kinds": KINDS,
            "before": rows[limit - 1]["id"] if len(rows) > limit else None}

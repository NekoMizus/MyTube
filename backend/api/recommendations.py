"""Read and change the same recommendation rules and consent used by the website."""

from dataclasses import asdict

from flask import abort, request

from ..accounts import database, transaction
from ..recommendations import (clear_samples, edit_exclusions, exclusions, managed_scope, personal, sample_counts,
                               scope_options)
from ..rules import (AVAILABILITY_MODES, BASIC, HOME_BLOCKS, MAX_PREVIEW_DELAY, OPTIONS, PENALTIES, PREVIEW_SETTINGS, RULES,
                     SCORE_DETAILS, TELEMETRY, effective, policy_rows, save_policy, save_preferences, saved_preferences)
from ..telemetry import collect
from .common import account, admin_only, api, body, require

DISPLAY = ("advanced", "score_detail", "availability", "preview_delay_ms", *PREVIEW_SETTINGS)
GROUPS = {"options": list(OPTIONS), "blocks": list(HOME_BLOCKS), "basic": list(BASIC), "telemetry": list(TELEMETRY)}


def description(key):
    desc = asdict(RULES[key])
    if key in HOME_BLOCKS:
        desc["modes"] = HOME_BLOCKS[key].modes
        desc["icon"] = HOME_BLOCKS[key].icon
    desc["telemetry"] = key in TELEMETRY
    return desc


@api.get("/v1/me/recommendations")
@account
def recommendations():
    values = saved_preferences()
    counts = sample_counts()
    rules = {}
    for key, rule in effective(values).items():
        rules[key] = {**description(key), **rule}
        if key in HOME_BLOCKS:
            rules[key]["mode"] = values[key + "_mode"]
        if key in TELEMETRY:
            rules[key]["samples"] = counts.get(key, 0)
    values["advanced"] = bool(values.get("advanced"))
    return {"rules": rules, "groups": GROUPS, "display": {key: values[key] for key in DISPLAY},
            "choices": {"score_detail": SCORE_DETAILS, "availability": AVAILABILITY_MODES,
                        "max_preview_delay_ms": MAX_PREVIEW_DELAY * 1000}}


def points(key, number):
    if type(number) is int or key in PENALTIES and type(number) is float:
        return str(number)
    abort(400)


def display_fields(display):
    if not isinstance(display, dict) or display.keys() - set(DISPLAY):
        abort(400)
    values = saved_preferences()
    for key in ("advanced", *PREVIEW_SETTINGS):
        if key in display and type(display[key]) is not bool:
            abort(400)
    fields = {k: display[k] for k in ("availability", "score_detail") if k in display}
    if display.get("advanced", values.get("advanced")):
        fields["advanced"] = "on"
    if any(key in display for key in PREVIEW_SETTINGS):
        fields["preview_settings"] = "1"
        for key in PREVIEW_SETTINGS:
            if display.get(key, values[key]):
                fields[key] = "on"
    if "preview_delay_ms" in display:
        delay = display["preview_delay_ms"]
        if type(delay) is not int or not 0 <= delay <= MAX_PREVIEW_DELAY * 1000 or delay % 10:
            abort(400)
        fields["preview_delay"] = str(delay / 1000)
    return fields


def checked_rules(rules):
    if not isinstance(rules, dict) or rules.keys() - RULES.keys():
        abort(400)
    for key, rule in rules.items():
        if not isinstance(rule, dict) or not rule:
            abort(400)
        yield key, rule


@api.patch("/v1/me/recommendations")
@account
def update_recommendations():
    data = body("rules", "display")
    if not data.get("rules") and not data.get("display"):
        abort(400)
    with transaction() as db:
        fields = display_fields(data.get("display", {}))
        limits = effective()
        for key, rule in checked_rules(data.get("rules", {})):
            allowed = {"value"}
            if key in TELEMETRY:
                allowed.update(("mode", "revision"))
                if not isinstance(rule.get("revision"), str) or not ("value" in rule or "mode" in rule):
                    abort(400)
                fields["previous_" + key] = rule["revision"]
                if "mode" in rule:
                    fields["mode_" + key] = rule["mode"]
            if key in HOME_BLOCKS:
                allowed.add("mode")
                if "mode" in rule:
                    if not isinstance(rule["mode"], str):
                        abort(400)
                    fields[key + "_mode"] = rule["mode"]
            if rule.keys() - allowed:
                abort(400)
            if not limits[key]["enabled"] and ("value" in rule or key in HOME_BLOCKS):
                abort(403)
            if "value" in rule:
                fields[key] = points(key, rule["value"])
        save_preferences(db, fields)
    return "", 204


@api.get("/v1/admin/recommendations")
@admin_only
def policies():
    scope = managed_scope(request.args.get("scope", "all"))
    rules = {key: description(key) for key in RULES}
    for (_, key), row in policy_rows([scope]).items():
        if key in rules:
            rules[key]["override"] = {"policy": "allow" if row["enabled"] else "deny",
                                      "minimum": row["minimum"], "maximum": row["maximum"]}
    return {"scope": scope, "scopes": scope_options(), "rules": rules, "groups": GROUPS}


@api.patch("/v1/admin/recommendations")
@admin_only
def update_policies():
    data = body("rules", required=("rules",))
    fields = {}
    for key, rule in checked_rules(data["rules"]):
        if "policy" not in rule or rule.keys() - {"policy", "minimum", "maximum"}:
            abort(400)
        fields["enabled_" + key] = rule["policy"]
        if "minimum" in rule:
            fields["min_" + key] = points(key, rule["minimum"])
        if "maximum" in rule:
            fields["max_" + key] = points(key, rule["maximum"])
    if not fields:
        abort(400)
    with transaction() as db:
        save_policy(db, managed_scope(request.args.get("scope", "all")), fields)
    return "", 204


def exclusion_scope():
    return managed_scope(request.args["scope"]) if "scope" in request.args else personal()


@api.get("/v1/exclusions")
@account
def list_exclusions():
    scope = exclusion_scope()
    if scope == personal():
        rows = [row for row in exclusions() if row["visible"]]
    else:
        rows = database().execute("SELECT * FROM exclusions WHERE scope = ? ORDER BY kind, label", (scope,))
    return {"items": [{"id": row["id"], "kind": row["kind"], "target": row["target"], "label": row["label"],
                       "visible": bool(row["visible"]), "locked": scope != row["scope"]} for row in rows]}


@api.post("/v1/exclusions")
@account
def exclude():
    scope = exclusion_scope()
    data = body("kind", "target", "label", "visible", required=("kind", "target"))
    if not all(isinstance(value, str) for key, value in data.items() if key != "visible"):
        abort(400)
    if "visible" in data and (scope == personal() or not isinstance(data["visible"], bool)):
        abort(400)
    if not data.get("visible"):
        data.pop("visible", None)
    edit_exclusions(scope, "add", data)
    return "", 204


@api.post("/v1/exclusions/import")
@account
def import_exclusions():
    videos = body("videos", required=("videos",))["videos"]
    if not isinstance(videos, list) or not 1 <= len(videos) <= 200 or not all(isinstance(v, str) for v in videos):
        abort(400)
    edit_exclusions(personal(), "migrate", {}, videos)
    return "", 204


@api.delete("/v1/exclusions")
@account
def restore():
    edit_exclusions(exclusion_scope(), "restore", {})
    return "", 204


@api.delete("/v1/exclusions/<int:entry_id>")
@account
def remove_exclusion(entry_id):
    if entry_id >= 2**63:
        abort(404)
    edit_exclusions(exclusion_scope(), "remove", {"id": entry_id})
    return "", 204


@api.post("/v1/exclusions/<int:entry_id>/visibility")
@admin_only
def toggle_visibility(entry_id):
    if entry_id >= 2**63:
        abort(404)
    edit_exclusions(exclusion_scope(), "visibility", {"id": entry_id})
    return "", 204


@api.post("/v1/telemetry")
def signals():
    require("session")
    data = body("sample", "video", "signals", "playlist", required=("sample", "video", "signals"))
    if not isinstance(data["signals"], dict) or any(
            not isinstance(signal, dict) or signal.keys() != {"revision", "value"}
            for signal in data["signals"].values()):
        abort(400)
    collect(data)
    return "", 204


@api.delete("/v1/telemetry/<rule>")
@account
def delete_samples(rule):
    clear_samples(rule)
    return "", 204

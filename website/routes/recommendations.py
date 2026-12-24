"""Recommendation pages and non-JavaScript form submissions."""

from math import isfinite

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ..client import FormError, call, segment
from . import legacy_json
from .admin import admin

recommendations = Blueprint("recommendations", __name__, url_prefix="/settings")


def rule_groups(settings):
    return {group: {key: settings["rules"][key] for key in keys} for group, keys in settings["groups"].items()}


def number(value, rule):
    try:
        result = int(value) if rule["step"] == 1 else float(value)
        if isfinite(result):
            return result
    except (ValueError, OverflowError):
        pass
    raise FormError(f"Enter a valid number for {rule['label']}.")


def display_fields(form, choices):
    display = {"advanced": "advanced" in form}
    display.update({key: form[key] for key in ("score_detail", "availability") if key in form})
    if "preview_settings" in form:
        display.update({key: key in form for key in ("hover_previews", "resume_previews")})
    if "preview_delay" in form:
        seconds = form.get("preview_delay", type=float)
        maximum = choices["max_preview_delay_ms"] // 1000
        if seconds is None or not 0 <= seconds <= maximum or seconds != round(seconds, 2):
            raise FormError(f"Use a preview delay from 0 to {maximum} seconds with up to two decimal places.")
        display["preview_delay_ms"] = round(seconds * 1000)
    return display


def save_preferences(settings, *, blocks_only=False):
    form = request.form
    rules = {}
    for key, rule in settings["rules"].items():
        block = key in settings["groups"]["blocks"]
        if blocks_only and not block:
            continue
        fields = {}
        if rule["enabled"]:
            if key in form:
                fields["value"] = number(form[key], rule)
            if block and key + "_mode" in form:
                fields["mode"] = form[key + "_mode"]
        if rule["telemetry"] and (fields or "mode_" + key in form):
            fields["revision"] = form.get("previous_" + key, rule["revision"])
            if "mode_" + key in form:
                fields["mode"] = form["mode_" + key]
        if fields:
            rules[key] = fields
    if rules or not blocks_only:
        display = {} if blocks_only else display_fields(form, settings["choices"])
        call("/me/recommendations", method="PATCH", data={"rules": rules, "display": display})


@recommendations.route("/recommendations", methods=["GET", "POST"])
def preferences():
    settings = call("/me/recommendations")
    if request.method == "POST":
        try:
            save_preferences(settings)
        except FormError as error:
            flash(str(error), "error")
        else:
            flash("Recommendation settings saved.")
        return redirect(url_for("recommendations.preferences"))
    groups = rule_groups(settings)
    modes = {key + "_mode": rule["mode"] for key, rule in groups["blocks"].items()}
    counts = {key: rule["samples"] for key, rule in groups["telemetry"].items()}
    choices = settings["choices"]
    return render_template("recommendations.html", counts=counts, limits=settings["rules"],
                           preferences=settings["display"] | modes, score_details=choices["score_detail"],
                           availability_modes=choices["availability"], max_preview_delay=choices["max_preview_delay_ms"] // 1000,
                           blocked=call("/exclusions")["items"], **groups)


@admin.route("/algorithm", methods=["GET", "POST"])
def algorithm():
    params = {"scope": request.args.get("scope", "all")}
    settings = call("/admin/recommendations", params=params)
    if request.method == "POST":
        try:
            rules = {}
            for key, rule in settings["rules"].items():
                if "enabled_" + key not in request.form:
                    continue
                fields = {"policy": request.form["enabled_" + key]}
                for prefix, name in (("min_", "minimum"), ("max_", "maximum")):
                    if prefix + key in request.form:
                        fields[name] = number(request.form[prefix + key], rule)
                rules[key] = fields
            if rules:
                call("/admin/recommendations", method="PATCH", params=params, data={"rules": rules})
        except FormError as error:
            flash(str(error), "error")
        else:
            flash("Recommendation policy saved.")
        return redirect(url_for("admin.algorithm", **params))
    limits = {key: {**policy, "enabled": policy["policy"] == "allow"}
              for key, rule in settings["rules"].items() if (policy := rule.get("override"))}
    return render_template("recommendations.html", scope=settings["scope"], choices=settings["scopes"],
                           limits=limits, managed=True, blocked=call("/exclusions", params=params)["items"],
                           **rule_groups(settings))


@recommendations.post("/home-blocks")
def home_blocks():
    try:
        save_preferences(call("/me/recommendations"), blocks_only=True)
    except FormError as error:
        flash(str(error), "error")
        return redirect(url_for("recommendations.preferences", _anchor="home-blocks"))
    return redirect(url_for("home"))


def edit_exclusions(params):
    form = request.form
    action = form.get("action", "add")
    if action == "add":
        data = {key: form[key] for key in ("kind", "target", "label") if key in form}
        if params:
            data["visible"] = "visible" in form
        call("/exclusions", method="POST", data=data, params=params)
    elif action == "remove":
        call("/exclusions/" + segment(form["id"]), method="DELETE", params=params)
    elif action == "visibility" and params:
        call("/exclusions/" + segment(form["id"]) + "/visibility", method="POST", params=params)
    elif action == "restore" and not params:
        call("/exclusions", method="DELETE")
    elif action == "migrate" and not params:
        call("/exclusions/import", method="POST", data={"videos": form.getlist("video")})
    else:
        abort(400)


def change_exclusions(**params):
    suggestions = request.headers.get("X-MyTube") == "suggestions"
    try:
        edit_exclusions(params)
    except FormError as error:
        if suggestions:
            return {"error": str(error)}, 400
        flash(str(error), "error")
    else:
        if suggestions:
            return "", 204
        flash("Suggestion list updated.")
    endpoint = "admin.algorithm" if params else "recommendations.preferences"
    return redirect(url_for(endpoint, _anchor="exclusions", **params))


@recommendations.post("/exclusions")
def personal_exclusions():
    return change_exclusions()


@admin.post("/algorithm/exclusions")
def managed_exclusions():
    return change_exclusions(scope=request.form["scope"])


@recommendations.post("/telemetry")
def signals():
    call("/telemetry", method="POST", data=legacy_json("playlist"))
    return "", 204


@recommendations.post("/telemetry/clear")
def clear_telemetry():
    call("/telemetry/" + segment(request.form["rule"]), method="DELETE")
    flash("Telemetry cleared. Your recording preferences are unchanged.")
    return redirect(url_for("recommendations.preferences", _anchor="telemetry"))

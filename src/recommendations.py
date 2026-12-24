"""Recommendation preferences and exclusions. Explicit navigation remains available."""

from pathlib import Path
import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .accounts import FormError, database, transaction
from .admin import admin
from .catalog import CHANNEL_ID
from .sources import VIDEO_ID
from .telemetry import SENTIMENT, collect
from .rules import (AVAILABILITY_MODES, BASIC, HOME_BLOCKS, MAX_PREVIEW_DELAY, OPTIONS, PENALTIES, SCORE_DETAILS,
                    TELEMETRY, effective, policy_rows, save_home_blocks, save_policy, save_preferences, saved_preferences)

recommendations = Blueprint("recommendations", __name__, url_prefix="/settings")


def init_recommendations(app):
    with app.app_context():
        database().executescript(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def personal():
    return f"mine:{g.user['id']}"


def scopes():
    if g.admin:
        return [personal()]
    return ["all", f"category:{g.user['category_id']}", f"user:{g.user['id']}", personal()]


def managed_scope(scope):
    if not g.admin:
        abort(403)
    if scope == "all":
        return scope
    match = re.fullmatch(r"(category|user):([1-9][0-9]{0,17})", scope)
    if not match:
        abort(400)
    query = ("SELECT id FROM categories WHERE id = ?" if match[1] == "category"
             else "SELECT id FROM users WHERE id = ? AND id != 1")
    if not database().execute(query, (int(match[2]),)).fetchone():
        abort(404)
    return scope


def scope_options():
    db = database()
    choices = {"all": "All members"}
    for row in db.execute("SELECT id, name FROM categories ORDER BY name"):
        choices[f"category:{row['id']}"] = "Category · " + row["name"]
    for row in db.execute("SELECT id, username FROM users WHERE id != 1 ORDER BY username"):
        choices[f"user:{row['id']}"] = "Account · " + row["username"]
    return choices


def exclusions():
    keys = scopes()
    marks = ",".join("?" for _ in keys)
    return database().execute(f"""
        SELECT * FROM exclusions WHERE scope IN ({marks}) ORDER BY kind, label COLLATE NOCASE
    """, keys).fetchall()


def channel_key(value):
    if CHANNEL_ID.fullmatch(value) or value.startswith("nv:"):
        return value
    return value.casefold()


def filter_suggestions(items):
    blocked = exclusions()
    videos = {row["target"] for row in blocked if row["kind"] == "video"}
    channels = {channel_key(row["target"]) for row in blocked if row["kind"] == "channel"}
    if not blocked:
        return list(items)

    def blocked_channel(item):
        if item.get("unknown_channel"):
            return False
        return any(channel_key(item[key]) in channels for key in ("channel_id", "uploader_id", "channel")
                   if item.get(key))

    return [item for item in items if item["id"] not in videos and not blocked_channel(item)]


def add_exclusion(db, scope, kind, target, label, visible):
    target = target.strip()
    if kind == "video":
        if not VIDEO_ID.fullmatch(target):
            raise FormError("Enter a YouTube ID or a Nico ID with the nv: prefix.")
    elif kind == "channel":
        if not target.isprintable() or not 1 <= len(target) <= 150:
            raise FormError("Enter a channel ID, handle or name.")
    else:
        abort(400)
    db.execute("""
        INSERT INTO exclusions (scope, kind, target, label, visible) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(scope, kind, target) DO UPDATE SET label = excluded.label, visible = excluded.visible
    """, (scope, kind, target, label.strip()[:200] or target, visible))


def edit_exclusions(scope, action, values, videos=()):
    mine = scope == personal()
    with transaction() as db:
        if not mine:
            managed_scope(scope)
        if action == "add":
            add_exclusion(db, scope, values.get("kind"), values.get("target", ""),
                          values.get("label", ""), mine or "visible" in values)
        elif action == "remove":
            if not db.execute("DELETE FROM exclusions WHERE scope = ? AND id = ?",
                              (scope, values.get("id"))).rowcount:
                abort(404)
        elif action == "visibility" and not mine:
            if not db.execute("UPDATE exclusions SET visible = NOT visible WHERE id = ? AND scope = ?",
                              (values.get("id"), scope)).rowcount:
                abort(404)
        elif action == "restore" and mine:
            db.execute("DELETE FROM exclusions WHERE scope = ?", (scope,))
        elif action == "migrate" and mine:
            for key in videos:
                add_exclusion(db, scope, "video", key, key, True)
        else:
            abort(400)


def change_exclusions(scope):
    mine = scope == personal()
    try:
        edit_exclusions(scope, request.form.get("action", "add"), request.form, request.form.getlist("video"))
    except FormError as error:
        if request.headers.get("X-MyTube") == "suggestions":
            return {"error": str(error)}, 400
        flash(str(error), "error")
    else:
        if request.headers.get("X-MyTube") == "suggestions":
            return "", 204
        flash("Suggestion list updated.")
    if mine:
        return redirect(url_for("recommendations.preferences", _anchor="exclusions"))
    return redirect(url_for("admin.algorithm", scope=scope, _anchor="exclusions"))


@recommendations.post("/exclusions")
def personal_exclusions():
    return change_exclusions(personal())


@admin.post("/algorithm/exclusions")
def managed_exclusions():
    return change_exclusions(managed_scope(request.form.get("scope", "")))


def sample_counts():
    return dict(database().execute("""
        SELECT rule, count(*) FROM signal_samples WHERE user_id = ? GROUP BY rule
    """, (g.user["id"],)))


@recommendations.route("/recommendations", methods=["GET", "POST"])
def preferences():
    if request.method == "POST":
        try:
            with transaction() as db:
                save_preferences(db, request.form)
        except FormError as error:
            flash(str(error), "error")
        else:
            flash("Recommendation settings saved.")
        return redirect(url_for("recommendations.preferences"))
    values = saved_preferences()
    counts = sample_counts()
    return render_template("recommendations.html", counts=counts, scope=personal(), limits=effective(values),
                           preferences=values, score_details=SCORE_DETAILS, availability_modes=AVAILABILITY_MODES,
                           max_preview_delay=MAX_PREVIEW_DELAY, blocks=HOME_BLOCKS,
                           options=OPTIONS, basic=BASIC, telemetry=TELEMETRY, blocked=[row for row in exclusions() if row["visible"]])


@admin.route("/algorithm", methods=["GET", "POST"])
def algorithm():
    scope = managed_scope(request.args.get("scope", "all"))
    if request.method == "POST":
        try:
            with transaction() as db:
                save_policy(db, scope, request.form)
        except FormError as error:
            flash(str(error), "error")
        else:
            flash("Recommendation policy saved.")
        return redirect(url_for("admin.algorithm", scope=scope))
    blocked = database().execute("SELECT * FROM exclusions WHERE scope = ? ORDER BY kind, label", (scope,))
    rules = {key: row for (_, key), row in policy_rows([scope]).items()}
    return render_template("recommendations.html", scope=scope, choices=scope_options(), limits=rules, blocks=HOME_BLOCKS,
                           options=OPTIONS, basic=BASIC, telemetry=TELEMETRY, managed=True, blocked=blocked.fetchall())


@recommendations.post("/home-blocks")
def home_blocks():
    try:
        with transaction() as db:
            save_home_blocks(db, request.form, effective())
    except FormError as error:
        flash(str(error), "error")
        return redirect(url_for("recommendations.preferences", _anchor="home-blocks"))
    return redirect(url_for("home"))


@recommendations.post("/telemetry")
def signals():
    if "watch" not in g.permissions:
        abort(403)
    collect(request.get_json())
    return "", 204


@recommendations.post("/telemetry/clear")
def clear_telemetry():
    clear_samples(request.form.get("rule", ""))
    flash("Telemetry cleared. Your recording preferences are unchanged.")
    return redirect(url_for("recommendations.preferences", _anchor="telemetry"))


def clear_samples(key):
    if key != "all" and key not in TELEMETRY:
        abort(400)
    args = (g.user["id"], key, key)
    with transaction() as db:
        db.execute("DELETE FROM signal_samples WHERE user_id = ? AND (? = 'all' OR rule = ?)", args)
        db.execute("""
            UPDATE signal_consent SET revision = hex(randomblob(16))
            WHERE user_id = ? AND (? = 'all' OR rule = ?)
        """, args)


def scoring_settings(rules=None, *, watch=False):
    if rules is None:
        rules = effective()
    if watch:
        rules = {key: rules[key] for key in BASIC if key not in ("subscribed", "partial", "unwatched")}
    scoring = BASIC | TELEMETRY
    if not watch and rules["diversity"]["points"] and not rules["random"]["points"]:
        scoring.update(PENALTIES)
    return {
        "rule_labels": {key: rule.label for key, rule in scoring.items()
                        if key in rules and rules[key]["points"]},
        "weights": {key: rule["points"] for key, rule in rules.items()
                    if key != "infinite_scroll" and key not in HOME_BLOCKS},
    }


@recommendations.app_context_processor
def feed_settings():
    if request.endpoint in ("playlists.view", "playback.clips") and g.get("user"):
        return {"recommendation_settings": {"availability": saved_preferences()["availability"]}}
    if request.endpoint not in ("home", "watch", "playback.shorts") or not g.get("user"):
        return {}
    return feed_context(request.endpoint)


def feed_context(view):
    values = saved_preferences()
    rules = effective(values)
    settings = {
        **scoring_settings(rules, watch=view == "watch"),
        "infinite_scroll": bool(rules["infinite_scroll"]["value"]),
        "personal": any(row["scope"] == personal() for row in exclusions()),
        "score_detail": values["score_detail"],
        "availability": values["availability"],
        "hover_previews": values["hover_previews"],
        "preview_delay_ms": values["preview_delay_ms"],
        "resume_previews": values["resume_previews"],
        "tracking": {key: rule["tracking"] for key, rule in rules.items() if rule.get("tracking")},
        "pending": any(rule.get("mode") == "pending" for rule in rules.values())
    }
    if view == "home":
        settings["blocks"] = {
            key: {"label": block.label, "icon": block.icon, "mode": values[key + "_mode"]}
            for key, block in HOME_BLOCKS.items() if rules[key]["value"]
        }
        return {"recommendation_settings": settings, "blocks": HOME_BLOCKS, "preferences": values, "limits": rules}
    if view in ("watch", "playback.shorts"):
        settings["rule_descriptions"] = {key: rule.description for key, rule in (BASIC | TELEMETRY | PENALTIES).items()}
        if "sentiment" in settings["tracking"]:
            settings["lexicon"] = SENTIMENT
    return {"recommendation_settings": settings}

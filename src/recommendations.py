"""Recommendation preferences and exclusions. Explicit navigation remains available."""

from pathlib import Path
import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .accounts import FormError, database, transaction
from .admin import admin
from .catalog import CHANNEL_ID
from .sources import VIDEO_ID

recommendations = Blueprint("recommendations", __name__, url_prefix="/settings")


def init_recommendations(app):
    with app.app_context():
        database().executescript(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
    app.register_blueprint(recommendations)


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
    return [item for item in items if item["id"] not in videos and
            not any(channel_key(item[key]) in channels for key in ("channel_id", "uploader_id", "channel")
                    if item.get(key))]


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


def change_exclusions(scope):
    mine = scope == personal()
    action = request.form.get("action", "add")
    try:
        with transaction() as db:
            if not mine:
                managed_scope(scope)
            if action == "add":
                add_exclusion(db, scope, request.form.get("kind"), request.form.get("target", ""),
                              request.form.get("label", ""), mine or "visible" in request.form)
            elif action == "remove":
                if not db.execute("DELETE FROM exclusions WHERE scope = ? AND id = ?",
                                  (scope, request.form.get("id"))).rowcount:
                    abort(404)
            elif action == "visibility" and not mine:
                if not db.execute("UPDATE exclusions SET visible = NOT visible WHERE id = ? AND scope = ?",
                                  (request.form.get("id"), scope)).rowcount:
                    abort(404)
            elif action == "restore" and mine:
                db.execute("DELETE FROM exclusions WHERE scope = ?", (scope,))
            elif action == "migrate" and mine:
                for key in request.form.getlist("video"):
                    add_exclusion(db, scope, "video", key, key, True)
            else:
                abort(400)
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


@recommendations.get("/recommendations")
def preferences():
    return render_template("recommendations.html", scope=personal(),
                           blocked=[row for row in exclusions() if row["visible"]])


@admin.get("/algorithm")
def algorithm():
    scope = managed_scope(request.args.get("scope", "all"))
    blocked = database().execute("SELECT * FROM exclusions WHERE scope = ? ORDER BY kind, label", (scope,))
    return render_template("recommendations.html", scope=scope, choices=scope_options(),
                           managed=True, blocked=blocked.fetchall())


@recommendations.app_context_processor
def feed_settings():
    if request.endpoint not in ("home", "watch") or not g.get("user"):
        return {}
    return {"recommendation_settings": {"personal": any(row["scope"] == personal() for row in exclusions())}}

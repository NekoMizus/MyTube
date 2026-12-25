"""Recommendation preferences and exclusions. Explicit navigation remains available."""

from dataclasses import asdict
from pathlib import Path
import re

from flask import abort, g

from .accounts import FormError, database, transaction
from .catalog import CHANNEL_ID
from .sources import VIDEO_ID
from .telemetry import SENTIMENT
from .rules import BASIC, HOME_BLOCKS, PENALTIES, TELEMETRY, effective, saved_preferences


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


def visible_suggestions(items):
    """Apply one set of account exclusions while streaming a candidate list."""
    blocked = exclusions()
    videos = {row["target"] for row in blocked if row["kind"] == "video"}
    channels = {channel_key(row["target"]) for row in blocked if row["kind"] == "channel"}
    if not blocked:
        yield from items
        return

    def blocked_channel(item):
        if item.get("unknown_channel"):
            return False
        return any(channel_key(item[key]) in channels for key in ("channel_id", "uploader_id", "channel")
                   if item.get(key))

    for item in items:
        if item["id"] not in videos and not blocked_channel(item):
            yield item


def filter_suggestions(items):
    return list(visible_suggestions(items))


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


def sample_counts():
    return dict(database().execute("""
        SELECT rule, count(*) FROM signal_samples WHERE user_id = ? GROUP BY rule
    """, (g.user["id"],)))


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
        rules = {key: rules[key] for key in (*BASIC, "random", "shuffle_count", "watch_queue_size")
                 if key not in ("subscribed", "partial", "unwatched")}
    scoring = BASIC | TELEMETRY
    if not watch and rules["diversity"]["points"] and not rules["random"]["points"]:
        scoring.update(PENALTIES)
    return {
        "rule_labels": {key: rule.label for key, rule in scoring.items()
                        if key in rules and rules[key]["points"]},
        "weights": {key: rule["points"] for key, rule in rules.items()
                    if key != "infinite_scroll" and key not in HOME_BLOCKS},
    }


def feed_settings(view):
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
        # The editor also needs disabled blocks and the choices for each one.
        settings["block_options"] = [
            {"id": key, **asdict(block), "mode": values[key + "_mode"],
             "enabled": rules[key]["enabled"], "value": rules[key]["value"]}
            for key, block in HOME_BLOCKS.items()
        ]
        settings["blocks"] = {
            key: {"label": block.label, "icon": block.icon, "mode": values[key + "_mode"]}
            for key, block in HOME_BLOCKS.items() if rules[key]["value"]
        }
        return settings
    if view in ("watch", "shorts"):
        settings["rule_descriptions"] = {key: rule.description for key, rule in (BASIC | TELEMETRY | PENALTIES).items()}
        if "sentiment" in settings["tracking"]:
            settings["lexicon"] = SENTIMENT
    return settings

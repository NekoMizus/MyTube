"""Recommendation policy, ranges and defaults shared by the settings forms and ranker."""

from dataclasses import dataclass

from flask import g

from .accounts import FormError, database


@dataclass(frozen=True)
class Rule:
    label: str
    description: str
    default: int
    minimum: int = -20
    maximum: int = 20


OPTIONS = {
    "history": Rule("Recent videos", "Use this many entries from your watch history.", 20, 0, 200),
    "likes": Rule("Liked video influence", "How much each liked video counts compared with one recent play.", 2, 0, 10),
    "random": Rule("Randomize Home", "Shuffle suggestions without scoring them. Exclusions still apply.", 0, 0, 1),
}
BASIC = {
    "channel": Rule("Same channel", "Videos by the same creator.", 6),
    "keywords": Rule("Similar keywords", "Titles that share words.", 4),
    "tags": Rule("Similar tags", "Shared tags and topics.", 5),
    "recency": Rule("Recency bias", "More recently published videos.", 2),
    "views": Rule("View count", "More total views.", 1),
    "like_count": Rule("Like count", "More total likes.", 1),
    "like_ratio": Rule("Like-to-view ratio", "A larger share of viewers liked the video.", 2),
    "comments": Rule("Comment count", "More discussion.", 1),
    "commenters": Rule("Same commenters", "Overlap among downloaded comment authors.", 2),
    "subscribers": Rule("Channel subscribers", "Larger channels.", 1),
    "subscribed": Rule("Channels you subscribe to", "Creators in your Subscriptions feed.", 4),
    "duration": Rule("Similar duration", "Videos of a similar length.", 2),
    "partial": Rule("Partially watched", "Videos with a saved playback position.", 2),
    "unwatched": Rule("Unwatched", "Videos outside your watch history.", 4),
    "easy": Rule("Easy start", "Videos downloaded to this library.", 2),
    "playlists": Rule("Same playlists", "Other entries in a common playlist.", 3),
    "next": Rule("Next on playlists", "Videos following a reference in a playlist.", 8),
    "novelty": Rule("New experience", "Different creators, tags and titles.", 1),
    "velocity": Rule("Views per day", "More views relative to time since publication.", 1),
}
RULES = OPTIONS | BASIC


def read_int(value, low, high):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise FormError("Use whole numbers for all settings.") from None
    if not low <= parsed <= high:
        raise FormError(f"Choose a value between {low} and {high}.")
    return parsed


def policy_rows(scopes):
    marks = ",".join("?" for _ in scopes)
    return {(row["scope"], row["rule"]): row for row in database().execute(
        f"SELECT * FROM rule_policy WHERE scope IN ({marks})", scopes)}


def policy_for(uid, category):
    scopes = ["all", f"category:{category}", f"user:{uid}"]
    policies = policy_rows(scopes)
    result = {}
    for key, rule in RULES.items():
        low, high = rule.minimum, rule.maximum
        enabled = True
        for scope in scopes:
            row = policies.get((scope, key))
            if not row or uid == 1:
                continue
            if row["enabled"] == 0:
                enabled = False
            low = max(low, row["minimum"])
            high = min(high, row["maximum"])
        result[key] = {"enabled": enabled and low <= high, "minimum": low, "maximum": high}
    return result


def effective():
    uid = g.user["id"]
    policy = policy_for(uid, g.user["category_id"])
    values = dict(database().execute("SELECT rule, points FROM rule_preferences WHERE user_id = ?", (uid,)))
    for key, bounds in policy.items():
        value = values.get(key, RULES[key].default)
        bounds["value"] = min(bounds["maximum"], max(bounds["minimum"], value)) if bounds["enabled"] else 0
    return policy


def save_policy(db, scope, form):
    for key, rule in RULES.items():
        if "enabled_" + key not in form:
            continue
        choice = form["enabled_" + key]
        if choice not in ("inherit", "allow", "deny"):
            raise FormError("Choose an available policy.")
        db.execute("DELETE FROM rule_policy WHERE scope = ? AND rule = ?", (scope, key))
        if choice == "inherit":
            continue
        low = read_int(form.get("min_" + key, rule.minimum), rule.minimum, rule.maximum)
        high = read_int(form.get("max_" + key, rule.maximum), low, rule.maximum)
        db.execute("INSERT INTO rule_policy VALUES (?, ?, ?, ?, ?)", (scope, key, choice == "allow", low, high))


def save_preferences(db, form):
    uid = g.user["id"]
    limits = effective()
    for key, rule in limits.items():
        if key not in form or not rule["enabled"]:
            continue
        value = read_int(form[key], rule["minimum"], rule["maximum"])
        db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, ?, ?)", (uid, key, value))
    db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, 'advanced', ?)", (uid, "advanced" in form))

"""Recommendation policy, ranges and defaults shared by the settings forms and ranker."""

from dataclasses import dataclass

from flask import g

from .accounts import FormError, database


@dataclass(frozen=True)
class Rule:
    label: str
    description: str
    default: int | float
    minimum: int = -20
    maximum: int = 20
    step: int | float = 1


@dataclass(frozen=True)
class HomeBlock:
    label: str
    icon: str
    description: str
    # Like score details, modes are stored by index. Append new choices at the end.
    modes: dict[str, str]


HOME_BLOCKS = {
    "block_shorts": HomeBlock("Shorts", "shorts", "Turn off to hide Shorts on Home. The Shorts page stays available.",
                              {"home": "Recommended", "unwatched": "Unwatched only", "latest": "Newest first",
                               "popular": "Most viewed"}),
    "block_music": HomeBlock("Music", "music", "Find music by topic or tag. Listen estimates use playback in this browser.",
                             {"listens": "Most listened", "least": "Least listened", "home": "Recommended",
                              "latest": "Newest first"}),
    "block_again": HomeBlock("Watch again", "replay", "Revisit videos in your watch history.",
                             {"recent": "Recently watched", "oldest": "Longest ago", "plays": "Most played"}),
    "block_creators": HomeBlock("Discover new creators", "users",
                                "One video per channel outside your history and subscriptions.",
                                {"home": "Recommended", "small": "Smaller channels", "low_views": "Fewer views",
                                 "latest": "Newest first"}),
    "block_subscriptions": HomeBlock("From your subscriptions", "subscriptions", "Catch up with channels you follow.",
                                     {"latest": "Newest first", "unwatched": "Unwatched only", "home": "Recommended"}),
}


PENALTIES = {
    "creator_penalty": Rule("Creator repetition penalty", "Points to subtract for each earlier video by the same creator.",
                            2, 0, 20, 0.01),
    "tag_penalty": Rule("Tag repetition penalty", "Points to subtract for each repeat of a tag or topic.",
                        0.1, 0, 20, 0.01),
}
OPTIONS = {
    "history": Rule("Recent videos", "Use this many entries from your watch history.", 20, 0, 200),
    "likes": Rule("Liked video influence", "How much each liked video counts compared with one recent play.", 2, 0, 10),
    "random": Rule("Randomize Home", "Shuffle all videos together to ignore points and the shuffle count.", 0, 0, 1),
    "shuffle_count": Rule("Shuffle count", "Shuffle this many ranked videos at a time. Use 1 to keep rank order.", 200, 1, 10000),
    "page_size": Rule("Videos per page", "How many Home recommendations to show at a time.", 50, 1, 500),
    "watch_queue_size": Rule("Recommendations to queue on Watch", "Check this many top recommendations for missing "
                             "downloads when playback starts. Set to 0 to disable automatic queuing.", 1, 0, 50),
    "diversity": Rule("Recommendation diversity", "Lower the scores of repeated creators and tags before shuffling. "
                      "Shuffle all skips this step.", 0, 0, 1),
    **PENALTIES,
    "infinite_scroll": Rule("Infinite scroll", "Load more videos automatically as you scroll through feeds, "
                            "channels, local search results and Watch recommendations.", 1, 0, 1),
}
BASIC = {
    "channel": Rule("Same channel", "Videos by the same creator.", 6),
    "keywords": Rule("Similar keywords", "Titles that share words.", 4),
    "tags": Rule("Similar tags", "Shared tags and topics.", 5),
    "recency": Rule("Recency bias", "More recently published videos.", 2),
    "views": Rule("High view count", "More total views.", 1),
    "low_views": Rule("Low view count", "Full points at zero views, tapering to none at 10,000 views.", 0),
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
TELEMETRY = {
    "completion": Rule("Completion percentage", "Favor subjects you watch past your usual completion percentage.", 5),
    "time": Rule("Time of day", "Learn which creators and topics you watch in each four-hour period.", 3),
    "weekday": Rule("Day of week", "Match your viewing habits on this day of the week.", 3),
    "season": Rule("Season", "Match your viewing habits for this quarter of the year.", 2),
    "resumes": Rule("Resume frequency", "Favor videos you often return to partway through.", 4),
    "playlist_frequency": Rule("Playlist frequency", "Favor videos from playlists you play often.", 4),
    "fatigue": Rule("Interest fatigue", "Reduce points for subjects you engage with less over time.", 3),
    "emerging": Rule("Emerging interests", "Favor subjects you have started watching more.", 4),
    "sentiment": Rule("Your comment sentiment", "Estimate your opinions from new local comments and replies.", 3),
    "audience": Rule("Audience sentiment alignment", "Learn which audience reactions match videos you enjoy.", 2),
    "conversion": Rule("Search to watch", "Favor subjects you watch after searching. Search terms stay out of this data.", 4),
}
BLOCK_RULES = {key: Rule(block.label, block.description, 1, 0, 1) for key, block in HOME_BLOCKS.items()}
RULES = OPTIONS | BLOCK_RULES | BASIC | TELEMETRY
COMMENT_RULES = {"sentiment", "audience"}
SCORE_DETAILS = ("low", "medium", "high")
AVAILABILITY_MODES = ("undownloaded", "downloaded", "both", "disabled")
PREVIEW_SETTINGS = ("hover_previews", "resume_previews")
MAX_PREVIEW_DELAY = 60


def read_int(value, low, high):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise FormError("Enter a whole number for this setting.") from None
    if not low <= parsed <= high:
        raise FormError(f"Choose a value between {low} and {high}.")
    return parsed


def read_points(key, value, low, high):
    if key not in PENALTIES:
        return read_int(value, low, high)
    # The preference and policy tables store integers. Keep penalties in hundredths.
    try:
        points = float(value)
    except ValueError:
        raise FormError("Enter a number for this penalty.") from None
    if not low <= points <= high or points != round(points, 2):
        raise FormError(f"Choose a penalty between {low} and {high} with up to two decimal places.")
    return points


def stored_points(key, value):
    return round(value * 100) if key in PENALTIES else value


def policy_values(row):
    values = dict(row)
    if values["rule"] in PENALTIES:
        values["minimum"] /= 100
        values["maximum"] /= 100
    return values


def preview_delay_ms(value):
    try:
        seconds = float(value)
    except ValueError:
        raise FormError("Enter a preview delay in seconds.") from None
    if not 0 <= seconds <= MAX_PREVIEW_DELAY or seconds != round(seconds, 2):
        raise FormError(f"Use a preview delay from 0 to {MAX_PREVIEW_DELAY} seconds with up to two decimal places.")
    return round(seconds * 1000)


def policy_rows(scopes):
    marks = ",".join("?" for _ in scopes)
    return {(row["scope"], row["rule"]): policy_values(row) for row in database().execute(
        f"SELECT * FROM rule_policy WHERE scope IN ({marks})", scopes)}


def policy_for(uid, category, permissions):
    scopes = ["all", f"category:{category}", f"user:{uid}"]
    policies = policy_rows(scopes)
    result = {}
    for key, rule in RULES.items():
        low, high = rule.minimum, rule.maximum
        enabled = True
        allowed = key not in TELEMETRY
        for scope in scopes:
            row = policies.get((scope, key))
            if not row:
                continue
            if row["enabled"]:
                allowed = True
            if uid == 1:
                continue
            if row["enabled"] == 0:
                enabled = False
            low = max(low, row["minimum"])
            high = min(high, row["maximum"])
        if key in TELEMETRY:
            enabled = enabled and "watch" in permissions and (low != 0 or high != 0)
            if key in COMMENT_RULES and "comments" not in permissions:
                enabled = False
        result[key] = {"enabled": enabled and allowed and low <= high, "minimum": low, "maximum": high}
    return result


def saved_preferences():
    values = dict(database().execute("SELECT rule, points FROM rule_preferences WHERE user_id = ?", (g.user["id"],)))
    for key in PENALTIES.keys() & values.keys():
        values[key] /= 100
    values["score_detail"] = SCORE_DETAILS[values.get("score_detail", 1)]
    values["availability"] = AVAILABILITY_MODES[values.get("availability", 0)]
    values.setdefault("preview_delay_ms", 2000)
    for key in PREVIEW_SETTINGS:
        values[key] = bool(values.get(key, True))
    for key, block in HOME_BLOCKS.items():
        mode = key + "_mode"
        values[mode] = tuple(block.modes)[values.get(mode, 0)]
    return values


def effective(values=None):
    db = database()
    uid = g.user["id"]
    policy = policy_for(uid, g.user["category_id"], g.permissions)
    if values is None:
        values = saved_preferences()
    choices = {row["rule"]: row for row in db.execute("SELECT * FROM signal_consent WHERE user_id = ?", (uid,))}
    for key, bounds in policy.items():
        value = values.get(key, RULES[key].default)
        if bounds["enabled"]:
            bounds["value"] = min(bounds["maximum"], max(bounds["minimum"], value))
        else:
            # Disabling the page size preference still needs to produce a usable feed.
            bounds["value"] = RULES[key].default if key == "page_size" else 0
        bounds["points"] = bounds["value"]
        if key in TELEMETRY:
            consent = choices.get(key)
            mode = consent["mode"] if consent else "off"
            bounds["mode"] = mode
            bounds["revision"] = consent["revision"] if consent else ""
            if mode != "use":
                bounds["points"] = 0
            if bounds["enabled"] and (mode == "record" or bounds["points"]):
                bounds["tracking"] = consent["revision"]
    return policy


def pause_unavailable(db):
    """When a policy or permission is revoked, require a fresh choice before resuming."""
    users = db.execute("""
        SELECT DISTINCT u.id, u.category_id, coalesce(u.watch, c.watch) AS watch,
                        coalesce(u.comments, c.comments) AS comments
        FROM signal_consent s JOIN users u ON u.id = s.user_id LEFT JOIN categories c ON c.id = u.category_id
        WHERE s.mode IN ('use', 'record')
    """).fetchall()
    for user in users:
        uid = user["id"]
        permissions = {name for name in ("watch", "comments") if uid == 1 or user[name]}
        limits = policy_for(uid, user["category_id"], permissions)
        active = db.execute("""
            SELECT s.rule, s.mode, p.points FROM signal_consent s
            LEFT JOIN rule_preferences p USING (user_id, rule)
            WHERE user_id = ? AND mode IN ('use', 'record')
        """, (uid,)).fetchall()
        for key, mode, points in active:
            rule = limits[key]
            value = TELEMETRY[key].default if points is None else points
            if not rule["enabled"] or mode == "use" and not min(rule["maximum"], max(rule["minimum"], value)):
                db.execute("""
                    UPDATE signal_consent SET mode = 'pending', revision = hex(randomblob(16))
                    WHERE user_id = ? AND rule = ?
                """, (uid, key))


def consent_choice(db, uid, key, rule, form, value):
    if form.get("previous_" + key, rule["revision"]) != rule["revision"]:
        raise FormError("Your telemetry choices changed. Review them before saving again.")
    mode = form.get("mode_" + key, rule["mode"])
    if mode not in ("use", "keep", "record", "erase", "off"):
        raise FormError(f"Choose what to do with your data for {TELEMETRY[key].label}.")
    if (mode == "off" and rule["mode"] != "off") or (mode == "use" and not value):
        raise FormError(f"For {TELEMETRY[key].label}, choose whether to erase, keep or continue recording data.")
    if mode in ("use", "record") and not rule["enabled"]:
        raise FormError("This rule is disabled.")
    if mode == rule["mode"]:
        return
    if mode == "erase":
        db.execute("DELETE FROM signal_consent WHERE user_id = ? AND rule = ?", (uid, key))
    else:
        db.execute("""
            INSERT INTO signal_consent (user_id, rule, mode) VALUES (?, ?, ?)
            ON CONFLICT(user_id, rule) DO UPDATE SET mode = excluded.mode, revision = excluded.revision
        """, (uid, key, mode))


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
        low = read_points(key, form.get("min_" + key, rule.minimum), rule.minimum, rule.maximum)
        high = read_points(key, form.get("max_" + key, rule.maximum), low, rule.maximum)
        db.execute("INSERT INTO rule_policy VALUES (?, ?, ?, ?, ?)",
                   (scope, key, choice == "allow", stored_points(key, low), stored_points(key, high)))
    pause_unavailable(db)


def save_home_blocks(db, form, limits):
    uid = g.user["id"]
    for key, block in HOME_BLOCKS.items():
        if not limits[key]["enabled"]:
            continue
        if key in form:
            value = read_int(form[key], 0, 1)
            db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, ?, ?)", (uid, key, value))
        mode = key + "_mode"
        if mode in form:
            if form[mode] not in block.modes:
                raise FormError(f"Choose an available option for {block.label}.")
            db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, ?, ?)",
                       (uid, mode, tuple(block.modes).index(form[mode])))


def save_preferences(db, form):
    uid = g.user["id"]
    limits = effective()
    save_home_blocks(db, form, limits)
    for key, rule in limits.items():
        if key in HOME_BLOCKS:
            continue
        value = rule["value"]
        if key in form and rule["enabled"]:
            value = read_points(key, form[key], rule["minimum"], rule["maximum"])
            db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, ?, ?)", (uid, key, stored_points(key, value)))
        if key in TELEMETRY and (key in form or "mode_" + key in form):
            consent_choice(db, uid, key, rule, form, value)
    db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, 'advanced', ?)", (uid, "advanced" in form))
    if "preview_settings" in form:
        db.executemany("INSERT OR REPLACE INTO rule_preferences VALUES (?, ?, ?)",
                       [(uid, key, key in form) for key in PREVIEW_SETTINGS])
    if "preview_delay" in form:
        db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, 'preview_delay_ms', ?)",
                   (uid, preview_delay_ms(form["preview_delay"])))
    if "score_detail" in form:
        detail = form["score_detail"]
        if detail not in SCORE_DETAILS:
            raise FormError("Choose Low, Medium or High for score details.")
        db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, 'score_detail', ?)",
                   (uid, SCORE_DETAILS.index(detail)))
    if "availability" in form:
        mode = form["availability"]
        if mode not in AVAILABILITY_MODES:
            raise FormError("Choose a video availability indicator setting.")
        db.execute("INSERT OR REPLACE INTO rule_preferences VALUES (?, 'availability', ?)",
                   (uid, AVAILABILITY_MODES.index(mode)))

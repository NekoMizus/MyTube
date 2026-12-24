"""Public ranking fields for the candidates on one page."""

from collections import defaultdict
import json
import re
from unicodedata import normalize

from flask import g

from .accounts import database
from .rules import effective
from .telemetry import apply_signals


def watch_terms(item):
    """Find library candidates with a connection to the playing video before ranking."""
    def normalized(value):
        return normalize("NFKC", value).lower().strip()

    terms = set()
    if not item.get("unknown_channel"):
        terms.add(("creator", item.get("channel_id") or (item.get("uploader_id") or item["channel"]).lower()))
    if item["title"] != item["id"]:
        terms.update(("word", word) for word in re.findall(r"[^\W_]+", normalized(item["title"])))
    for tag in [*item.get("tags", []), item.get("topic")]:
        if tag and tag.strip():
            terms.add(("tag", normalized(tag)))
    for field in ("playlists", "commenters"):
        terms.update((field, value) for value in item.get(field, []))
    return terms


def sort_entries(items, preference):
    if not preference or preference["mode"] == "source":
        return items
    mode = preference["mode"]
    if mode == "custom":
        ranks = {entry: index for index, entry in enumerate(json.loads(preference["sequence"]))}
        return sorted(items, key=lambda item: ranks.get(item["entry_id"], len(ranks)))
    field = "view_count" if mode == "popular" else "timestamp"
    direction = 1 if mode == "oldest" else -1
    return sorted(items, key=lambda item: (field not in item, direction * item.get(field, 0)))


def playlist_features(items):
    """Use the same visible sequence as playback, including repeated entries."""
    db = database()
    preferences = {row["playlist_id"]: row for row in db.execute("""
        SELECT * FROM playlist_orders WHERE viewer IN (0, ?) ORDER BY viewer
    """, (g.user["id"],))}
    lists = defaultdict(list)
    for row in db.execute("""
        SELECT p.playlist_id, p.id AS entry_id, p.video_id AS id, v.timestamp, v.view_count
        FROM playlist_items p JOIN videos v ON v.id = p.video_id
        WHERE ? OR v.original IS NOT NULL ORDER BY p.playlist_id, p.position
    """, ("download" in g.permissions,)):
        lists[row["playlist_id"]].append({key: value for key, value in dict(row).items() if value is not None})
    for key, entries in lists.items():
        previous = None
        for entry in sort_entries(entries, preferences.get(key)):
            item = items.get(entry["id"])
            if item:
                playlists = item.setdefault("playlists", [])
                if not playlists or playlists[-1] != key:
                    playlists.append(key)
                if previous:
                    previous.setdefault("next_ids", []).append(item["id"])
            previous = item


def attach_features(candidates, *, personalized=True, terms_only=False, rules=None):
    items = {item["id"]: item for item in candidates}
    if not items:
        return
    if rules is None:
        rules = effective()
    playlist_rules = ("playlists", "next", "playlist_frequency") if personalized else ("playlists", "next")
    playlists = any(rules[key]["points"] for key in playlist_rules)
    if playlists and not terms_only:
        playlist_features(items)
    commenters = "comments" in g.permissions and rules["commenters"]["value"]
    db = database()
    keys = list(items)
    authors = {}
    for start in range(0, len(keys), 500):
        batch = keys[start:start + 500]
        marks = ",".join("?" for _ in batch)
        if playlists and terms_only:
            # Membership alone determines matches. Skip ordering the entire collection.
            for key, playlist in db.execute(f"""
                SELECT DISTINCT video_id, playlist_id FROM playlist_items WHERE video_id IN ({marks})
            """, batch):
                items[key].setdefault("playlists", []).append(playlist)
        for row in db.execute(f"""
            SELECT v.id, v.like_count, d.tags, coalesce(d.comment_count,
                (SELECT count(*) FROM comments c WHERE c.video_id = v.id)) AS comment_count
            FROM videos v LEFT JOIN video_details d ON d.video_id = v.id WHERE v.id IN ({marks})
        """, batch):
            item = items[row["id"]]
            if row["tags"]:
                item["tags"] = json.loads(row["tags"])
            if row["like_count"] is not None:
                item["like_count"] = row["like_count"]
            item["comment_count"] = row["comment_count"]
        if commenters:
            # Per-response IDs allow overlap scoring without sending names or comment text.
            for key, author in db.execute(f"""
                SELECT DISTINCT video_id, author FROM comments
                WHERE video_id IN ({marks}) AND position < 200 AND author IS NOT NULL
            """, batch):
                items[key].setdefault("commenters", []).append(authors.setdefault(author, len(authors)))
    if personalized:
        apply_signals(items, rules)

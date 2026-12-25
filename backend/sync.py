"""Private, opt-in activity shared by an account's first-party devices."""

import json
import re
import secrets

from flask import abort, g

from .accounts import database, load_account, transaction
from .sources import VIDEO_ID

BATCH_SIZE = 500
PAGE_SIZE = 100
SEARCH_LIMIT = 100
HISTORIES = ("watch", "search")
VIDEO_KINDS = ("watch", "progress", "rating", "saved", "comment")
PREVIEW_TEXT = ("title", "channel", "channel_id", "uploader_id")
PREVIEW_FLAGS = ("unknown_channel", "is_short")
PREVIEW_NUMBERS = ("duration", "view_count", "timestamp")


def check_session(*, watch=True):
    # Recheck inside the transaction in case the device was signed out.
    load_account()
    if not g.user:
        abort(401)
    if watch and "watch" not in g.permissions:
        abort(403)


def enable_sync():
    with transaction() as db:
        check_session()
        generation = g.user["sync_generation"]
        if not generation:
            generation = secrets.token_hex(16)
            db.execute("INSERT INTO account_sync VALUES (?, ?, ?)",
                       (g.user["id"], generation, secrets.token_hex(16)))
        return {"user": g.user["id"], "generation": generation}


def erase_sync(generation):
    with transaction() as db:
        check_session(watch=False)
        if not generation or generation != g.user["sync_generation"]:
            abort(409)
        db.execute("DELETE FROM account_sync WHERE user_id = ?", (g.user["id"],))


def visible_revision(revision):
    # Losing or regaining access to comments also changes the visible snapshot.
    return ("c" if "comments" in g.permissions else "0") + revision[1:]


def read_sync(after, since):
    with database() as db:
        db.execute("BEGIN")
        check_session()
        uid = g.user["id"]
        result = {"user": uid, "generation": None, "revision": None, "items": [], "next": None}
        if not g.user["sync_generation"]:
            return result
        revision = visible_revision(g.user["sync_revision"])
        if not after and since == revision:
            return None
        rows = db.execute("""
            SELECT sequence, payload FROM sync_items WHERE user_id = ? AND sequence > ?
            AND (? OR kind != 'comment') ORDER BY sequence LIMIT ?
        """, (uid, after, "comments" in g.permissions, PAGE_SIZE + 1)).fetchall()
        result.update(generation=g.user["sync_generation"], revision=revision)
        result["items"] = [json.loads(row["payload"]) for row in rows[:PAGE_SIZE]]
        if len(rows) > PAGE_SIZE:
            result["next"] = rows[PAGE_SIZE - 1]["sequence"]
        return result


def export_sync(db, uid):
    rows = db.execute("SELECT payload FROM sync_items WHERE user_id = ? ORDER BY sequence", (uid,))
    return {"enabled": bool(g.user["sync_generation"]), "items": [json.loads(row[0]) for row in rows]}


def merge_targets(db, keep, other, *, channel):
    """Move private entries with a duplicate page. Keep the most recent value on collisions."""
    if channel:
        # Subscriptions made before discovery may still use the old handle.
        handle = db.execute("SELECT handle FROM channels WHERE id = ?", (other,)).fetchone()
        if handle and handle[0] and handle[0] not in (keep, other):
            move_entries(db, keep, handle[0], channel=True)
    move_entries(db, keep, other, channel=channel)


def move_entries(db, keep, other, *, channel):
    kinds = ("subscription",) if channel else VIDEO_KINDS
    field = "$.channel" if channel else "$.video_id"
    for kind in kinds:
        db.execute("""
            UPDATE account_sync SET revision = lower(hex(randomblob(16)))
            WHERE user_id IN (SELECT user_id FROM sync_items WHERE target = ? AND kind = ?)
        """, (other, kind))
        db.execute("""
            DELETE FROM sync_items AS old WHERE target = ? AND kind = ? AND EXISTS (
                SELECT 1 FROM sync_items AS newer WHERE newer.user_id = old.user_id
                AND newer.kind = old.kind AND newer.target = ? AND newer.comment_id = old.comment_id
                AND newer.sequence > old.sequence)
        """, (other, kind, keep))
        db.execute("""
            UPDATE OR REPLACE sync_items SET target = ?, payload = json_set(payload, ?, ?)
            WHERE target = ? AND kind = ?
        """, (keep, field, keep, other, kind))


def text(value, maximum):
    return isinstance(value, str) and 0 < len(value) <= maximum and bool(value.strip()) and "\0" not in value


def check_preview(data):
    # Never persist arbitrary card data, media links or temporary credentials.
    if not isinstance(data, dict) or not {"title", "channel"} <= data.keys():
        abort(400)
    for name, value in data.items():
        if name in PREVIEW_TEXT and text(value, 1000):
            continue
        if name in PREVIEW_FLAGS and type(value) is bool:
            continue
        if name in PREVIEW_NUMBERS and type(value) in (int, float) and abs(value) < 2**63:
            continue
        abort(400)


def validate(item):
    """Return the identity of one typed change and whether it removes the item."""
    if not isinstance(item, dict):
        abort(400)
    kind = item.get("kind")
    remove = item.get("remove", False)
    if type(remove) is not bool:
        abort(400)
    fields = {"kind"}
    comment_id = ""
    if kind in VIDEO_KINDS:
        target = item.get("video_id")
        if not isinstance(target, str) or not VIDEO_ID.fullmatch(target):
            abort(400)
        fields.add("video_id")
    elif kind == "search":
        target = item.get("query")
        if not text(target, 200) or target != target.strip():
            abort(400)
        fields.add("query")
    elif kind == "subscription":
        target = item.get("channel")
        if not text(target, 512):
            abort(400)
        fields.add("channel")
    elif kind in ("pause", "clear"):
        target = item.get("history")
        if target not in HISTORIES:
            abort(400)
        fields.add("history")
        if kind == "pause":
            if type(item.get("paused")) is not bool:
                abort(400)
            fields.add("paused")
    else:
        abort(400)

    if kind in (*HISTORIES, "saved", "subscription", "comment"):
        fields.add("remove")
    if kind == "progress":
        seconds = item.get("seconds")
        if type(seconds) not in (int, float) or not 0 <= seconds < 1_000_000_000:
            abort(400)
        fields.add("seconds")
        remove = seconds == 0
    elif kind == "rating":
        rating = item.get("value")
        if type(rating) is not int or rating not in (-1, 0, 1):
            abort(400)
        fields.add("value")
        remove = rating == 0
    elif kind == "saved" and not remove and "preview" in item:
        check_preview(item["preview"])
        fields.add("preview")
    elif kind == "comment":
        if "comments" not in g.permissions:
            abort(403)
        comment_id = item.get("id")
        if (not isinstance(comment_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", comment_id)
                or comment_id == "root"):
            abort(400)
        fields.add("id")
        if not remove:
            stamp = item.get("timestamp")
            if (not text(item.get("text"), 10_000) or not text(item.get("parent"), 512)
                    or item["parent"] == comment_id or type(stamp) not in (int, float) or not 0 <= stamp < 10**12):
                abort(400)
            fields.update(("text", "parent", "timestamp"))
    if item.keys() - fields:
        abort(400)
    return target, comment_id, remove


def apply_change(db, uid, item, merge):
    target, comment_id, remove = validate(item)
    kind = item["kind"]
    if merge and (remove or kind == "clear"):
        abort(400)
    if kind == "clear":
        db.execute("DELETE FROM sync_items WHERE user_id = ? AND kind = ?", (uid, target))
        return
    # Use the same visibility rules as navigation when accepting a stale device ID.
    if kind in VIDEO_KINDS:
        row = db.execute("""
            SELECT m.kept_id FROM video_merges m JOIN videos v ON v.id = m.kept_id
            WHERE m.source_id = ? AND (? OR v.original IS NOT NULL)
        """, (target, "download" in g.permissions)).fetchone()
        if row:
            target = row[0]
            item = dict(item, video_id=target)
    elif kind == "subscription":
        row = db.execute("""
            SELECT m.kept_id FROM channel_merges m JOIN channels c ON c.id = m.source_id
            WHERE (m.source_id = :key OR c.handle = :key COLLATE NOCASE)
            AND (:download OR m.kept_id IN (SELECT page_id FROM local_channel_pages))
            ORDER BY m.source_id = :key DESC LIMIT 1
        """, {"key": target, "download": "download" in g.permissions}).fetchone()
        if row:
            target = row[0]
            item = dict(item, channel=target)
    identity = (uid, kind, target, comment_id)
    if remove:
        if kind == "comment":
            # UNION visits each ID once, even if edits created a cycle. CROSS JOIN
            # keeps the parent first so SQLite can look up its replies by index.
            db.execute("""
                WITH RECURSIVE thread(id) AS (
                    VALUES (:id)
                    UNION
                    SELECT c.comment_id FROM thread t CROSS JOIN sync_items c
                    WHERE c.user_id = :uid AND c.kind = 'comment' AND c.target = :video
                    AND json_extract(c.payload, '$.parent') = t.id
                )
                DELETE FROM sync_items WHERE user_id = :uid AND kind = 'comment' AND target = :video
                AND comment_id IN thread
            """, {"uid": uid, "video": target, "id": comment_id})
        else:
            db.execute("DELETE FROM sync_items WHERE user_id = ? AND kind = ? AND target = ? AND comment_id = ?", identity)
        return
    if kind in HISTORIES and db.execute("""
        SELECT 1 FROM sync_items WHERE user_id = ? AND kind = 'pause' AND target = ?
        AND json_extract(payload, '$.paused')
    """, (uid, kind)).fetchone():
        return
    # A repeated play moves to the front. Initial imports leave existing entries intact.
    conflict = "IGNORE" if merge else "REPLACE"
    db.execute(f"""
        INSERT OR {conflict} INTO sync_items(user_id, kind, target, comment_id, payload)
        VALUES (?, ?, ?, ?, ?)
    """, (*identity, json.dumps(item, ensure_ascii=False)))
    if kind == "search":
        db.execute("""
            DELETE FROM sync_items WHERE user_id = ? AND kind = 'search' AND sequence <= (
                SELECT sequence FROM sync_items WHERE user_id = ? AND kind = 'search'
                ORDER BY sequence DESC LIMIT 1 OFFSET ?)
        """, (uid, uid, SEARCH_LIMIT))


def update_sync(generation, changes, merge, batch):
    if not isinstance(changes, list) or not 1 <= len(changes) <= BATCH_SIZE or type(merge) is not bool:
        abort(400)
    with transaction() as db:
        check_session()
        if not generation or generation != g.user["sync_generation"]:
            abort(409)
        uid = g.user["id"]
        if batch is not None:
            if not re.fullmatch("[a-zA-Z0-9_-]{1,80}", batch):
                abort(400)
            if not db.execute("INSERT OR IGNORE INTO sync_receipts VALUES (?, ?)", (uid, batch)).rowcount:
                return {"revision": visible_revision(g.user["sync_revision"])}
            db.execute("""
                DELETE FROM sync_receipts WHERE user_id = ? AND rowid <= (
                    SELECT rowid FROM sync_receipts WHERE user_id = ? ORDER BY rowid DESC LIMIT 1 OFFSET 256)
            """, (uid, uid))
        for item in changes:
            apply_change(db, uid, item, merge)
        revision = secrets.token_hex(16)
        db.execute("UPDATE account_sync SET revision = ? WHERE user_id = ?", (revision, uid))
        return {"revision": visible_revision(revision)}

"""Account upload alerts and shared daily channel checks."""

from threading import Event, Thread

from flask import Blueprint, abort, current_app, g, request

from .accounts import FormError, database, purge_expired_accounts, transaction
from .channels import channel_url, record_uploads
from .jobs import enqueue, permitted
from .library import video_thumbnail
from .links import watch_link

notifications = Blueprint("notifications", __name__)

# Apply the same visibility rules as the library to both the badge and the inbox.
VISIBLE_UPLOADS = """
    FROM channel_bells b
    JOIN upload_events e ON e.channel_id = b.channel_id AND e.id > b.since
    JOIN library_pages v ON v.id = e.video_id AND v.channel_id = e.channel_id
    WHERE b.user_id = ? AND v.list_position IS NOT NULL AND (? OR v.original IS NOT NULL)
"""


@notifications.get("/notifications")
@notifications.app_template_global()
def notification_summary():
    db = database()
    viewer = (g.user["id"], "download" in g.permissions)
    channels = [row[0] for row in db.execute("""
        SELECT DISTINCT s.page_id FROM channel_bells b JOIN channel_sources s ON s.id = b.channel_id
        WHERE user_id = ? AND (? OR s.page_id IN (SELECT page_id FROM local_channel_pages))
    """, viewer)]
    unread = db.execute("SELECT count(*) " + VISIBLE_UPLOADS + " AND e.id > b.seen", viewer).fetchone()[0]
    return {"user": g.user["id"], "channels": channels, "unread": unread}


@notifications.post("/channels/<channel_id>/notifications")
def set_bell(channel_id):
    values = request.form.getlist("enabled")
    if len(values) != 1 or values[0] not in ("0", "1"):
        abort(400)
    return update_bell(channel_id, values[0] == "1")


def update_bell(channel_id, enabled):
    uid = g.user["id"]
    needs_check = False
    with transaction() as db:
        # Each provider needs its own refresh job and unread baseline. A new
        # bell choice applies to the whole page without rewriting old alerts.
        sources = db.execute("""
            SELECT id, videos_updated > datetime('now', '-1 day') AS fresh
            FROM channel_sources c WHERE page_id = (SELECT page_id FROM channel_sources WHERE id = ?)
                AND (? OR EXISTS (SELECT 1 FROM videos WHERE channel_id = c.id AND original IS NOT NULL))
        """, (channel_id, not enabled or "download" in g.permissions)).fetchall()
        if enabled:
            if not sources:
                abort(404)
            for source in sources:
                key = source["id"]
                if not channel_url(key):
                    abort(404)
                inserted = db.execute("INSERT OR IGNORE INTO channel_bells (user_id, channel_id) VALUES (?, ?)",
                                      (uid, key)).rowcount
                if inserted and source["fresh"]:
                    record_uploads(db, key)
                elif inserted and "download" in g.permissions:
                    needs_check = True
        else:
            db.executemany("DELETE FROM channel_bells WHERE user_id = ? AND channel_id = ?",
                           ((uid, source["id"]) for source in sources))
    if needs_check:
        current_app.extensions["channel_checks"].set()
    return notification_summary()


@notifications.post("/notifications/read")
def read_notifications():
    return inbox(mark_read=True)


def inbox(*, mark_read=False):
    """Open the most recent alerts and acknowledge only the current snapshot."""
    uid = g.user["id"]
    with transaction() as db:
        rows = db.execute("""
            SELECT e.id, v.id AS video_id, v.title, v.channel, e.id > b.seen AS unread,
                   v.original, v.thumbnail, v.cached_thumbnail,
                   CAST(strftime('%s', e.created) AS INTEGER) AS timestamp
        """ + VISIBLE_UPLOADS + " ORDER BY e.id DESC LIMIT 50", (uid, "download" in g.permissions)).fetchall()
        if rows and mark_read:
            db.execute("UPDATE channel_bells SET seen = max(seen, ?) WHERE user_id = ?", (rows[0]["id"], uid))
    videos = [{"id": row["video_id"], "local": bool(row["original"]),
               "url": watch_link(row["video_id"]), "title": row["title"] or row["video_id"],
               "thumbnail": video_thumbnail(row["video_id"], row),
               "channel": row["channel"], "timestamp": row["timestamp"], "unread": bool(row["unread"])}
              for row in rows]
    return {**notification_summary(), "videos": videos}


def queue_channel_checks():
    """One request per due channel, charged to a listener with permission and quota."""
    queued = 0
    with transaction() as db:
        purge_expired_accounts(db)
        due = db.execute("""
            SELECT DISTINCT b.channel_id FROM channel_bells b JOIN channels c ON c.id = b.channel_id
            WHERE c.videos_updated IS NULL OR c.videos_updated <= datetime('now', '-1 day')
            ORDER BY c.videos_updated
        """)
        for key, in due:
            url = channel_url(key)
            if not url:
                continue
            params = {"url": url, "action": "videos", "expected_id": key}
            for uid, in db.execute("SELECT user_id FROM channel_bells WHERE channel_id = ?", (key,)):
                user = permitted(db, uid, "channel")
                if not user:
                    continue
                try:
                    job_id, existing = enqueue(db, uid, user["category_id"], "channel", params, daily=True)
                except FormError:
                    continue
                if job_id and not existing:
                    queued += 1
                break
            # Leave room for interactive requests between batches.
            if queued >= 5:
                break
    if queued:
        current_app.extensions["downloads"].start()


def init_notifications(app):
    wake = app.extensions["channel_checks"] = Event()

    def check():
        while True:
            wake.clear()
            try:
                with app.app_context():
                    queue_channel_checks()
            except Exception:
                app.logger.exception("Could not schedule channel updates")
            wake.wait(60)

    if not app.testing:
        Thread(target=check, name="mytube-channel-checks", daemon=True).start()

"""SQLite-backed, single-consumer download queue. HTTP requests never own worker resources."""

import json
from math import ceil
from pathlib import Path
import sqlite3
from threading import Event, Lock, Thread
from time import monotonic, sleep, time

from flask import abort, current_app, g

from .accounts import FormError, database, transaction
from .downloader import queue_options
from .events import record
from .pacing import SourceBusy

WINDOWS = {"hourly": "1 hour", "daily": "1 day", "weekly": "7 days", "monthly": "30 days"}
ACTIVE = "state IN ('queued','running')"
VISIBLE_JOB = """(:admin OR j.user_id = :uid OR EXISTS (
    SELECT 1 FROM job_followers f WHERE f.job_id = j.id AND f.user_id = :uid))"""


def init_jobs():
    schema = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    with transaction() as db:
        columns = {col["name"]: col for col in db.execute("PRAGMA table_info(jobs)")}
        if columns and "background" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN background INTEGER NOT NULL DEFAULT 0")
    if columns and columns["user_id"]["notnull"]:
        # Rebuild the old foreign key so account deletion leaves shared jobs,
        # worker leases and pooled category usage intact.
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TEMP TABLE saved_jobs AS SELECT * FROM jobs;
            CREATE TEMP TABLE saved_followers AS SELECT * FROM job_followers;
            DROP TABLE job_followers;
            DROP TABLE jobs;
        """ + schema + """
            INSERT INTO jobs SELECT * FROM saved_jobs;
            INSERT INTO job_followers SELECT * FROM saved_followers;
            DROP TABLE saved_followers;
            DROP TABLE saved_jobs;
            COMMIT;
        """)
    else:
        db.executescript(schema)


def permitted(db, uid, kind):
    row = db.execute("""
        SELECT u.category_id, coalesce(u.watch, c.watch) AS watch,
               coalesce(u.download, c.download) AS download, coalesce(u.comments, c.comments) AS comments
        FROM users u LEFT JOIN categories c ON c.id = u.category_id WHERE u.id = ?
        AND NOT EXISTS (SELECT 1 FROM account_deletions WHERE user_id = u.id)
    """, (uid,)).fetchone()
    if kind in ("youniverse", "storage") and uid != 1:
        return None
    if row and (uid == 1 or (row["watch"] and row["download"] and (kind != "comments" or row["comments"]))):
        return row
    return None


def limit_targets(target):
    if target == "category":
        return database().execute("""
            SELECT c.id AS target, c.name, l.hourly, l.daily, l.weekly, l.monthly FROM categories c
            LEFT JOIN download_limits l ON l.category_id = c.id ORDER BY c.name
        """)
    if target == "user":
        return database().execute("""
            SELECT u.id AS target, u.username AS name, l.hourly, l.daily, l.weekly, l.monthly FROM users u
            LEFT JOIN download_limits l ON l.user_id = u.id WHERE u.id != 1 ORDER BY u.username
        """)
    abort(400)


def set_limits(user_id, category_id, limits):
    if (user_id is None) == (category_id is None) or user_id == 1:
        abort(400)
    key = user_id if user_id is not None else category_id
    if type(key) is not int or not 0 < key < 2**63:
        abort(400)
    values = [limits[window] for window in WINDOWS]
    if any(v is not None and (type(v) is not int or not 0 <= v <= 10**9) for v in values):
        raise FormError("Use whole numbers between 0 and 1 billion, or leave the limit blank.")
    try:
        with transaction() as db:
            db.execute("DELETE FROM download_limits WHERE user_id = ? OR category_id = ?", (user_id, category_id))
            db.execute("""
                INSERT INTO download_limits (user_id, category_id, hourly, daily, weekly, monthly)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, category_id, *values))
    except sqlite3.IntegrityError:
        abort(404)


class QueueBusy(FormError):
    """Short-term backpressure, distinct from configured account and category limits."""


def throttle(db, uid, category):
    if uid == 1:
        return None
    recent = db.execute("""
        SELECT count(*) FROM jobs WHERE user_id = ? AND created > datetime('now', '-1 minute')
    """, (uid,)).fetchone()[0]
    if recent >= 10 or db.execute(f"SELECT count(*) FROM jobs WHERE user_id = ? AND {ACTIVE}",
                                  (uid,)).fetchone()[0] >= 5:
        raise QueueBusy("Too many downloads at once. Wait a minute and try again.")
    for row in db.execute("SELECT * FROM download_limits WHERE user_id = ? OR category_id = ?", (uid, category)):
        field, value, label = ("user_id", uid, "Account") if row["user_id"] else ("category_id", category, "Category")
        for key, window in WINDOWS.items():
            if row[key] is None:
                continue
            used = db.execute(f"""
                SELECT count(*) FROM jobs WHERE {field} = ? AND created > datetime('now', ?)
            """, (value, "-" + window)).fetchone()[0]
            if used >= row[key]:
                raise FormError(f"{label} download limit reached ({row[key]} per {window}).")


def enqueue(db, uid, category, kind, params, *, daily=False, background=False):
    """Join or create work for a permitted account inside the caller's transaction."""
    payload = json.dumps(params, sort_keys=True)
    if daily and db.execute("""
        SELECT 1 FROM jobs WHERE kind = ? AND payload = ? AND created > datetime('now', '-1 day')
    """, (kind, payload)).fetchone():
        return None, False
    existing = db.execute(f"SELECT id FROM jobs WHERE kind = ? AND payload = ? AND {ACTIVE}",
                          (kind, payload)).fetchone()
    if existing:
        # Opening a suggestion or choosing it for Next promotes the same pending job.
        if not background:
            db.execute("UPDATE jobs SET background = 0 WHERE id = ? AND background = 1", (existing[0],))
        db.execute("INSERT OR IGNORE INTO job_followers VALUES (?, ?)", (existing[0], uid))
        return existing[0], True
    throttle(db, uid, category)
    job_id = db.execute("""
        INSERT INTO jobs (user_id, category_id, kind, payload, background) VALUES (?, ?, ?, ?, ?)
    """, (uid, category, kind, payload, background)).lastrowid
    return job_id, False


def request_job(kind, params):
    uid = g.user["id"]
    with transaction() as db:
        user = permitted(db, uid, kind)
        if not user:
            abort(403)
        return enqueue(db, uid, user["category_id"], kind, params)


def worker_for(kind):
    return current_app.extensions["bulk" if kind == "youniverse" else "downloads"]


def availability():
    """Report watch requests visible in the viewer's queue without sending browsing lists."""
    if "download" not in g.permissions:
        abort(403)
    rows = database().execute(f"""
        WITH recent AS (
            SELECT j.id FROM jobs j WHERE j.kind = 'watch' AND {VISIBLE_JOB}
            ORDER BY j.id DESC LIMIT 100
        )
        SELECT json_extract(j.payload, '$.video_id') AS video_id, j.state, v.original
        FROM jobs j LEFT JOIN videos v ON v.id = json_extract(j.payload, '$.video_id')
        WHERE j.id IN (
            SELECT id FROM recent UNION SELECT j.id FROM jobs j
            WHERE j.kind = 'watch' AND {ACTIVE} AND {VISIBLE_JOB}
        )
        ORDER BY j.id
    """, {"admin": g.admin, "uid": g.user["id"]})
    # Newer attempts supersede failures. The file can arrive before metadata finishes.
    states = {row["video_id"]: "downloaded" if row["original"] else row["state"]
              for row in rows if row["video_id"]}
    return {"user": g.user["id"], "videos": {k: v for k, v in states.items() if v != "done"}}


def report_progress(stage, **metrics):
    """Keep only the latest snapshot. Completion replaces it with the final result."""
    if not g or not (job := g.get("running_job")):
        return
    now = monotonic()
    if stage == g.get("last_stage") and now - g.last_update < 0.5:
        return
    g.last_stage, g.last_update = stage, now
    try:
        db = database()
        if not db.in_transaction:
            with db:
                db.execute("""
                    UPDATE jobs SET result = ? WHERE id = ? AND attempt = ? AND state = 'running'
                """, (json.dumps(dict(stage=stage, **metrics)), job["id"], job["attempt"] + 1))
    except sqlite3.Error:
        current_app.logger.warning("Could not update download progress")


def queue_entries():
    # A large batch must never push the running job off the page.
    rows = database().execute(f"""
        WITH recent AS (
            SELECT j.id FROM jobs j WHERE {VISIBLE_JOB} AND j.state IN ('done','failed')
            ORDER BY j.id DESC LIMIT 100
        ), visible AS (
            SELECT j.id FROM jobs j WHERE {ACTIVE} AND {VISIBLE_JOB}
            UNION ALL SELECT id FROM recent
        ), ordered AS (
            SELECT j.id, count(*) FILTER (WHERE state = 'queued') OVER () AS waiting,
                   row_number() OVER (ORDER BY state = 'running' DESC, state = 'queued' DESC,
                                      CASE WHEN state = 'queued' THEN j.background END,
                                      CASE WHEN state = 'queued' THEN j.id ELSE -j.id END) AS position
            FROM visible JOIN jobs j USING (id)
        )
        SELECT j.id, j.kind, j.created, j.state, j.status, j.payload, j.result, o.waiting,
               coalesce(v.title, c.name, p.title,
                        (SELECT title FROM channel_playlists WHERE playlist_id = json_extract(j.payload, '$.key') LIMIT 1),
                        (SELECT title FROM seed_videos WHERE id = json_extract(j.payload, '$.video_id')),
                        (SELECT title FROM related_videos WHERE id = json_extract(j.payload, '$.video_id') LIMIT 1)
               ) AS title,
               CASE WHEN :admin OR j.user_id = :uid THEN u.username END AS username
        FROM ordered o JOIN jobs j ON j.id = o.id LEFT JOIN users u ON j.user_id = u.id
        LEFT JOIN videos v ON v.id = coalesce(json_extract(j.payload, '$.video_id'),
            CASE WHEN json_extract(j.payload, '$.scope') = 'video' THEN json_extract(j.payload, '$.target') END)
        LEFT JOIN channels c ON c.id = coalesce(json_extract(j.payload, '$.expected_id'),
            json_extract(j.result, '$.channel_id'),
            CASE WHEN json_extract(j.payload, '$.scope') = 'channel' THEN json_extract(j.payload, '$.target') END)
        LEFT JOIN playlists p ON p.id = coalesce(json_extract(j.payload, '$.key'),
            CASE WHEN json_extract(j.payload, '$.scope') = 'playlist' THEN json_extract(j.payload, '$.target') END)
        WHERE o.position <= 100 ORDER BY o.position
    """, {"admin": g.admin, "uid": g.user["id"]})
    entries = []
    waiting = 0
    for row in rows:
        item = dict(row)
        waiting = item.pop("waiting")
        params = json.loads(item.pop("payload"))
        result = json.loads(item.pop("result") or "null") or {}
        if item["state"] == "running" and result:
            item["progress"] = result
        if item["state"] == "failed":
            item["error"] = result.get("error")
        target = (params.get("video_id") or params.get("key") or params.get("expected_id")
                  or params.get("url") or params.get("dataset") or params.get("target"))
        if params.get("scope") == "selection":
            target = f"{len(target)} selected videos"
        entries.append({**item, "target": target, "language": params.get("language"), "action": params.get("action")})
    return {"items": entries, "waiting": waiting, "user": g.user["id"]}


def claim(lane):
    """One job runs in each queue across app processes. Recover a stalled worker after two minutes."""
    with transaction() as db:
        db.execute("""
            UPDATE jobs SET state = 'queued', result = NULL WHERE state = 'running'
            AND heartbeat < datetime('now', '-2 minutes')
        """)
        if db.execute(f"SELECT 1 FROM jobs WHERE state = 'running' AND {lane}").fetchone():
            return None
        row = db.execute(f"""
            SELECT * FROM jobs WHERE state = 'queued' AND {lane} ORDER BY background, id LIMIT 1
        """).fetchone()
        if row:
            db.execute("""
                UPDATE jobs SET state = 'running', heartbeat = CURRENT_TIMESTAMP, attempt = attempt + 1
                WHERE id = ?
            """, (row["id"],))
        return row


def keep_alive(app, job, stop):
    while not stop.wait(30):
        with app.app_context(), database() as db:
            db.execute("UPDATE jobs SET heartbeat = CURRENT_TIMESTAMP WHERE id = ? AND attempt = ?",
                       (job["id"], job["attempt"] + 1))


def wait_for_source(lane):
    """Wait under the worker lease, outside transactions. Pick up admin edits while waiting."""
    previous = database().execute("SELECT * FROM queue_timing WHERE lane = ?", (lane,)).fetchone()
    while previous:
        options = queue_options()
        delay = max(options["job_delay"], previous["retry_after"])
        if previous["failed"]:
            delay = max(delay, options["failure_delay"])
        remaining = previous["finished"] + delay - time()
        if remaining <= 0:
            break
        report_progress("Waiting for download rate limit", eta=ceil(remaining))
        sleep(min(remaining, 5))


class DownloadQueue:
    def __init__(self, app, handlers, *, bulk=False):
        self.app = app
        self.handlers = handlers
        self.lock = Lock()
        self.busy = False
        self.lane = "kind = 'youniverse'" if bulk else "kind != 'youniverse'"
        self.name = "bulk" if bulk else "downloads"
        app.extensions[self.name] = self
        with app.app_context():
            if database().execute(f"SELECT 1 FROM jobs WHERE {ACTIVE} AND {self.lane} LIMIT 1").fetchone():
                self.start()

    def start(self, *, background=True):
        with self.lock:
            if self.busy:
                return
            self.busy = True
        if background:
            Thread(target=self.drain, name="mytube-downloads", daemon=True).start()
        else:
            self.drain()

    def drain(self):
        try:
            while True:
                with self.app.app_context():
                    row = claim(self.lane)
                    if row:
                        self.run(row)
                        continue
                    # Serialize this final check with start() so an enqueue cannot be lost.
                    with self.lock:
                        if not database().execute(f"SELECT 1 FROM jobs WHERE {ACTIVE} AND {self.lane} LIMIT 1").fetchone():
                            self.busy = False
                            return
                # Another process owns the lease. Recheck for abandoned jobs periodically.
                Event().wait(5)
        except Exception:
            with self.lock:
                self.busy = False
            self.app.logger.exception("Queue stopped before the next download")

    def run(self, job):
        uid, kind = job["user_id"], job["kind"]
        stop = Event()
        heartbeat = Thread(target=keep_alive, args=(self.app, job, stop), daemon=True)
        heartbeat.start()
        detail = None
        attempted = False
        retry_after = 0
        try:
            g.running_job = job
            allowed = permitted(database(), uid, kind)
            if allowed and kind != "storage":
                wait_for_source(self.name)
                if not database().execute("""
                    SELECT 1 FROM jobs WHERE id = ? AND attempt = ? AND state = 'running'
                """, (job["id"], job["attempt"] + 1)).fetchone():
                    return
                allowed = permitted(database(), uid, kind)
            if not allowed:
                result, code = {"error": "Download permission was revoked."}, 403
            else:
                if kind != "storage":
                    g.queue_options = queue_options()
                    attempted = True
                result = self.handlers[kind](**json.loads(job["payload"]))
                code = 200 if result is not None else 204
        except SourceBusy as exc:
            retry_after = exc.delay
            result, code = {"error": str(exc)}, 502
        except FormError as exc:
            result, code = {"error": str(exc)}, 400
        except Exception as exc:
            detail = type(exc).__name__
            self.app.logger.warning("%s job %d failed (%s)", kind, job["id"], detail)
            result, code = {"error": "Download failed. Check the source and try again."}, 502
        finally:
            g.pop("running_job", None)
            stop.set()
            heartbeat.join()
        state = "done" if code < 400 else "failed"
        with transaction() as db:
            updated = db.execute("""
                UPDATE jobs SET state = ?, result = ?, status = ? WHERE id = ? AND attempt = ? AND state = 'running'
            """, (state, json.dumps(result if result is not None else ""), code, job["id"], job["attempt"] + 1))
            if updated.rowcount and attempted:
                db.execute("""
                    INSERT OR REPLACE INTO queue_timing (lane, finished, failed, retry_after) VALUES (?, ?, ?, ?)
                """, (self.name, time(), code >= 400, retry_after))
        record("download" if code < 400 else "error", f"{kind} job #{job['id']} {state}",
               user_id=uid, status=code, detail=detail)

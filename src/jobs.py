"""SQLite-backed, single-consumer download queue. HTTP requests never own worker resources."""

import json
from pathlib import Path
import sqlite3
from threading import Event, Lock, Thread

from flask import Blueprint, abort, current_app, g, render_template, request, url_for

from .accounts import FormError, database, transaction
from .events import record

jobs = Blueprint("jobs", __name__)
WINDOWS = {"hourly": "1 hour", "daily": "1 day", "weekly": "7 days", "monthly": "30 days"}
ACTIVE = "state IN ('queued','running')"
VISIBLE_JOB = """(:admin OR j.user_id = :uid OR EXISTS (
    SELECT 1 FROM job_followers f WHERE f.job_id = j.id AND f.user_id = :uid))"""


def init_jobs():
    schema = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    db = database()
    if any(col["name"] == "user_id" and col["notnull"] for col in db.execute("PRAGMA table_info(jobs)")):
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
    if kind == "youniverse" and uid != 1:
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


def throttle(db, uid, category):
    if uid == 1:
        return None
    recent = db.execute("""
        SELECT count(*) FROM jobs WHERE user_id = ? AND created > datetime('now', '-1 minute')
    """, (uid,)).fetchone()[0]
    if recent >= 10 or db.execute(f"SELECT count(*) FROM jobs WHERE user_id = ? AND {ACTIVE}",
                                  (uid,)).fetchone()[0] >= 5:
        return "Too many downloads at once. Wait a minute and try again."
    for row in db.execute("SELECT * FROM download_limits WHERE user_id = ? OR category_id = ?", (uid, category)):
        field, value, label = ("user_id", uid, "Account") if row["user_id"] else ("category_id", category, "Category")
        for key, window in WINDOWS.items():
            if row[key] is None:
                continue
            used = db.execute(f"""
                SELECT count(*) FROM jobs WHERE {field} = ? AND created > datetime('now', ?)
            """, (value, "-" + window)).fetchone()[0]
            if used >= row[key]:
                return f"{label} download limit reached ({row[key]} per {window})."
    return None


def enqueue(db, uid, category, kind, params, *, daily=False):
    """Join or create work for a permitted account inside the caller's transaction."""
    payload = json.dumps(params, sort_keys=True)
    if daily and db.execute("""
        SELECT 1 FROM jobs WHERE kind = ? AND payload = ? AND created > datetime('now', '-1 day')
    """, (kind, payload)).fetchone():
        return None, False
    existing = db.execute(f"SELECT id FROM jobs WHERE kind = ? AND payload = ? AND {ACTIVE}",
                          (kind, payload)).fetchone()
    if existing:
        db.execute("INSERT OR IGNORE INTO job_followers VALUES (?, ?)", (existing[0], uid))
        return existing[0], True
    reason = throttle(db, uid, category)
    if reason:
        raise FormError(reason)
    job_id = db.execute("""
        INSERT INTO jobs (user_id, category_id, kind, payload) VALUES (?, ?, ?, ?)
    """, (uid, category, kind, payload)).lastrowid
    return job_id, False


def request_job(kind, params):
    uid = g.user["id"]
    with transaction() as db:
        user = permitted(db, uid, kind)
        if not user:
            abort(403)
        return enqueue(db, uid, user["category_id"], kind, params)


def submit(kind, **params):
    try:
        job_id, existing = request_job(kind, params)
    except FormError as exc:
        return {"error": str(exc)}, 429, {"Retry-After": "60"}
    queue = current_app.extensions["bulk" if kind == "youniverse" else "downloads"]
    if existing or kind == "youniverse" or "respond-async" in request.headers.get("Prefer", ""):
        queue.start()
        return waiting(job_id)
    # Keep the blocking response contract for existing API clients if the worker is idle.
    queue.start(background=False)
    return status(job_id)


def waiting(job_id, **progress):
    return {"id": job_id, **progress}, 202, {"Location": url_for("jobs.status", job_id=job_id), "Retry-After": "2"}


@jobs.get("/jobs/<int:job_id>")
def status(job_id):
    if job_id >= 2**63:
        abort(404)
    job = database().execute("""
        SELECT id, kind, state, payload, result, status FROM jobs WHERE id = ? AND
        (? OR user_id = ? OR EXISTS (SELECT 1 FROM job_followers WHERE job_id = jobs.id AND user_id = ?))
    """, (job_id, g.admin, g.user["id"], g.user["id"])).fetchone()
    if not job:
        abort(404)
    if job["state"] in ("queued", "running"):
        current_app.extensions["bulk" if job["kind"] == "youniverse" else "downloads"].start()
        if job["kind"] == "watch" and "download" in g.permissions:
            video_id = json.loads(job["payload"])["video_id"]
            row = database().execute("SELECT has_info, original FROM videos WHERE id = ?", (video_id,)).fetchone()
            return waiting(job_id, has_info=bool(row and row["has_info"]), local=bool(row and row["original"]))
        return waiting(job_id)
    return json.loads(job["result"]), job["status"]


@jobs.get("/jobs/availability")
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


@jobs.get("/settings/queue")
def queue():
    return render_template("queue.html", rows=queue_entries())


def queue_entries():
    rows = database().execute(f"""
        SELECT j.id, j.kind, j.created, j.state, j.status, j.payload,
               CASE WHEN :admin OR j.user_id = :uid THEN u.username END AS username
        FROM jobs j LEFT JOIN users u ON j.user_id = u.id
        WHERE {VISIBLE_JOB}
        ORDER BY j.id DESC LIMIT 100
    """, {"admin": g.admin, "uid": g.user["id"]})
    entries = []
    for row in rows:
        item = dict(row)
        params = json.loads(item.pop("payload"))
        target = (params.get("video_id") or params.get("key") or params.get("expected_id")
                  or params.get("url") or params.get("dataset"))
        entries.append({**item, "target": target, "language": params.get("language")})
    return entries


def claim(lane):
    """One job runs in each queue across app processes. Recover a stalled worker after two minutes."""
    with transaction() as db:
        db.execute("""
            UPDATE jobs SET state = 'queued' WHERE state = 'running'
            AND heartbeat < datetime('now', '-2 minutes')
        """)
        if db.execute(f"SELECT 1 FROM jobs WHERE state = 'running' AND {lane}").fetchone():
            return None
        row = db.execute(f"SELECT * FROM jobs WHERE state = 'queued' AND {lane} ORDER BY id LIMIT 1").fetchone()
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


class DownloadQueue:
    def __init__(self, app, handlers, *, bulk=False):
        self.app = app
        self.handlers = handlers
        self.lock = Lock()
        self.busy = False
        self.lane = "kind = 'youniverse'" if bulk else "kind != 'youniverse'"
        app.extensions["bulk" if bulk else "downloads"] = self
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
        try:
            if not permitted(database(), uid, kind):
                result, code = {"error": "Download permission was revoked."}, 403
            else:
                result = self.handlers[kind](**json.loads(job["payload"]))
                code = 200 if result is not None else 204
        except Exception as exc:
            detail = type(exc).__name__
            self.app.logger.warning("%s job %d failed (%s)", kind, job["id"], detail)
            result, code = {"error": "Download failed. Check the source and try again."}, 502
        finally:
            stop.set()
            heartbeat.join()
        state = "done" if code < 400 else "failed"
        with transaction() as db:
            db.execute("""
                UPDATE jobs SET state = ?, result = ?, status = ? WHERE id = ? AND attempt = ?
            """, (state, json.dumps(result if result is not None else ""), code, job["id"], job["attempt"] + 1))
        record("download" if code < 400 else "error", f"{kind} job #{job['id']} {state}",
               user_id=uid, status=code, detail=detail)

"""Admin-managed library roots, download destinations and staging."""

from pathlib import Path
import os
import shutil
import sqlite3
from tempfile import NamedTemporaryFile, TemporaryDirectory

from flask import abort, current_app

from .accounts import FormError, database, transaction
from .sources import VIDEO_ID, folder_name, source

PURPOSES = {"stage": "Working directory", "yt": "YouTube videos", "nv": "Nico videos"}


def merge_storage(db, keep, other):
    """Inherit a pending destination only if the kept page has no files or assignment."""
    db.execute("""
        UPDATE OR IGNORE pending_storage SET video_id = :keep
        WHERE video_id = :other
        AND NOT EXISTS (SELECT 1 FROM imports WHERE video_id = :keep)
        AND NOT EXISTS (SELECT 1 FROM video_locations WHERE video_id = :keep)
        AND NOT EXISTS (SELECT 1 FROM videos WHERE id = :keep AND original IS NOT NULL)
    """, {"keep": keep, "other": other})
    db.execute("DELETE FROM pending_storage WHERE video_id = ?", (other,))


def repair_merged_storage():
    # Older merges could leave several choices for an unassigned page. Prefer the latest.
    with transaction() as db:
        rows = db.execute("""
            SELECT m.kept_id, m.source_id FROM video_merges m
            JOIN pending_storage p ON p.video_id = m.source_id ORDER BY p.rowid DESC
        """).fetchall()
        for keep, other in rows:
            merge_storage(db, keep, other)


def storage_settings():
    db = database()
    locations = db.execute("""
        SELECT s.id, s.label, s.path, count(l.video_id) AS total FROM storage s
        LEFT JOIN video_storage l ON l.storage_id = s.id GROUP BY s.id ORDER BY label
    """).fetchall()
    rules = dict(db.execute("SELECT purpose, storage_id FROM storage_rules"))
    return locations, rules


def add_location(label, path):
    label = label.strip()
    path = validate_location(label, path.strip())
    try:
        with database() as db:
            return db.execute("INSERT INTO storage (label, path) VALUES (?, ?)", (label, path)).lastrowid
    except sqlite3.IntegrityError:
        raise FormError("Use a unique label and directory.") from None


def remove_location(key):
    if type(key) is not int or not 0 < key < 2**63:
        abort(400)
    try:
        with database() as db:
            if not db.execute("DELETE FROM storage WHERE id = ?", (key,)).rowcount:
                abort(404)
    except sqlite3.IntegrityError:
        raise FormError("You can only remove unused locations.") from None


def assign_location(key, purpose, topic=""):
    if type(key) is not int or not 0 <= key < 2**63 or not isinstance(purpose, str) or not isinstance(topic, str):
        abort(400)
    topic = topic.strip().casefold()
    if purpose == "topic" and topic and len(topic) <= 100 and topic.isprintable():
        purpose += ":" + topic
    elif purpose not in PURPOSES or topic:
        raise FormError("Choose a purpose or enter a topic.")
    try:
        with transaction() as db:
            db.execute("DELETE FROM storage_rules WHERE purpose = ?", (purpose,))
            if key:
                db.execute("INSERT INTO storage_rules VALUES (?, ?)", (purpose, key))
    except sqlite3.IntegrityError:
        raise FormError("Choose an available directory.") from None


def storage_paths():
    paths = {0: Path(current_app.config["VIDEOS"])}
    paths.update({row["id"]: Path(row["path"]) for row in database().execute("SELECT id, path FROM storage")})
    return paths


def validate_location(label, value):
    if not 1 <= len(label) <= 60 or not label.isprintable():
        raise FormError("Give the directory a label of 1–60 characters.")
    path = Path(value)
    if not path.is_absolute() or not value.isprintable() or len(value) > 1024:
        raise FormError("Use an absolute path to an existing directory.")
    try:
        location = path.resolve(strict=True)
        if not location.is_dir() or location in storage_paths().values():
            raise FormError("Choose a different directory.")
        root = Path(current_app.root_path)
        # Protect the downloaded client and the old combined checkout during upgrades.
        public = (root / "client/website/static", root / "website/static")
        if location == Path(location.anchor) or any(location.is_relative_to(folder.resolve()) for folder in public):
            raise FormError("Use a dedicated directory outside the public site.")
        with TemporaryDirectory(dir=location, prefix=".mytube-check-"):
            pass
    except (OSError, RuntimeError):
        raise FormError("MyTube needs an existing, writable directory. Check the mount and permissions.") from None
    return str(location)


def rule_path(purpose):
    row = database().execute("""
        SELECT path FROM storage JOIN storage_rules r ON storage.id = r.storage_id WHERE purpose = ?
    """, (purpose,)).fetchone()
    return Path(row[0]) if row else None


def staging():
    directory = rule_path("stage") or Path(current_app.config["STAGING"])
    if directory.is_symlink() or not directory.is_dir():
        raise OSError("Working directory unavailable")
    return TemporaryDirectory(dir=directory, prefix=".mytube-stage-")


def video_folder(key, *, topic=None):
    if not VIDEO_ID.fullmatch(key):
        raise ValueError("Unknown video")
    row = database().execute("""
        SELECT s.path, v.topic, coalesce(i.video_id, p.video_id) AS pinned FROM (SELECT ? AS id) k
        LEFT JOIN videos v ON v.id = k.id
        LEFT JOIN active_imports i ON i.video_id = k.id
        LEFT JOIN video_locations l ON l.video_id = k.id
        LEFT JOIN pending_storage p ON p.video_id = k.id
        LEFT JOIN storage s ON s.id = coalesce(l.storage_id, p.storage_id)
    """, (key,)).fetchone()
    root = Path(current_app.config["VIDEOS"])
    if row["path"]:
        root = Path(row["path"])
    elif not row["pinned"]:
        topic = topic or row["topic"]
        by_topic = rule_path("topic:" + topic.strip().casefold()) if topic else None
        root = by_topic or rule_path(source(key)) or root
    folder = root / folder_name(key)
    if root.is_symlink() or folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError("Invalid library path")
    return folder


def ensure_root(root):
    # Never create a replacement mount point on the system drive if a disk disappears.
    if root == Path(current_app.config["VIDEOS"]):
        root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink() or not root.is_dir():
        raise OSError("Invalid library path")


def ensure_folder(folder):
    ensure_root(folder.parent)
    if folder.is_symlink():
        raise OSError("Invalid library path")
    folder.mkdir(exist_ok=True)


def publish(asset, folder):
    """Copy to a private sibling when a rename cannot cross filesystems."""
    if not asset.is_file() or asset.is_symlink() or folder.is_symlink():
        raise OSError("Invalid asset")
    target = folder / asset.name
    if asset.stat().st_dev == folder.stat().st_dev:
        asset.replace(target)
        return
    with NamedTemporaryFile(dir=folder, delete=False, prefix=".mytube-") as handle:
        local = Path(handle.name)
    try:
        shutil.copyfile(asset, local)
        os.replace(local, target)
    finally:
        local.unlink(missing_ok=True)

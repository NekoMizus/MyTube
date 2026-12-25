"""Move whole video folders in the same queue as downloads."""

import errno
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from flask import abort, current_app

from .accounts import FormError, database, transaction
from .jobs import report_progress
from .library import canonical_id, sync_library
from .sources import VIDEO_ID, folder_name
from .storage import ensure_root, storage_paths


def targets(scope, target):
    """Resolve the whole selection, independent of client pagination, tabs and filters."""
    db = database()
    if scope == "video" and VIDEO_ID.fullmatch(target):
        # Remote search results can be assigned before the first download.
        target = canonical_id(db, target)
        selection = "SELECT ? AS id"
    elif scope == "selection" and isinstance(target, list):
        target = json.dumps(target)
        selection = """
            SELECT DISTINCT coalesce(m.kept_id, t.value) AS id FROM json_each(?) t
            LEFT JOIN video_merges m ON m.source_id = t.value
        """
    elif scope == "playlist" and db.execute("SELECT 1 FROM playlists WHERE id = ?", (target,)).fetchone():
        selection = "SELECT DISTINCT video_id AS id FROM playlist_items WHERE playlist_id = ?"
    elif scope == "channel" and db.execute("SELECT 1 FROM channels WHERE id = ?", (target,)).fetchone():
        selection = """
            WITH sources AS (SELECT id FROM channel_sources WHERE page_id =
                             (SELECT page_id FROM channel_sources WHERE id = ?)),
            uploads AS (
                SELECT id FROM videos WHERE channel_id IN sources
                UNION SELECT id FROM seed_videos WHERE channel_id IN sources
                UNION SELECT id FROM library_related WHERE channel_id IN sources
            )
            SELECT DISTINCT coalesce(m.kept_id, u.id) AS id FROM uploads u
            LEFT JOIN video_merges m ON m.source_id = u.id
        """
    else:
        abort(404)
    return db.execute(f"""
        SELECT t.id, coalesce(l.storage_id, p.storage_id,
               CASE WHEN i.video_id IS NOT NULL OR p.video_id IS NOT NULL THEN 0 END) AS location,
               i.video_id IS NOT NULL OR l.video_id IS NOT NULL AS imported
        FROM ({selection}) t
        LEFT JOIN active_imports i ON i.video_id = t.id
        LEFT JOIN video_locations l ON l.video_id = t.id
        LEFT JOIN pending_storage p ON p.video_id = t.id
    """, (target,)).fetchall()


def storage_options(scope, target):
    sync_library()
    rows = targets(scope, target)
    assigned = {row["location"] for row in rows}
    locations = database().execute("SELECT id, label FROM storage ORDER BY label")
    return {"total": len(rows), "current": assigned.pop() if len(assigned) == 1 else None,
            "locations": [dict(row) for row in locations]}


def check_destination(location):
    if type(location) is not int or location not in storage_paths():
        raise FormError("Choose an available storage label.")


def relocate(scope, target, location):
    sync_library()
    paths = storage_paths()
    try:
        root = paths[location]
        ensure_root(root)
    except (OSError, KeyError):
        raise FormError("Storage unavailable. Check the destination drive and try again.") from None
    rows = targets(scope, target)
    if not rows:
        raise FormError("There are no videos to assign yet.")
    pending = []
    failed = []
    for index, (key, previous, imported) in enumerate(rows):
        report_progress("Setting storage", completed=index, total=len(rows))
        if previous == location:
            continue
        try:
            if not VIDEO_ID.fullmatch(key):
                raise ValueError("Invalid video")
            destination = root / folder_name(key)
            if destination.is_symlink() or destination.exists():
                raise FileExistsError
            if imported:
                move_folder(key, paths[previous] / destination.name, destination, location, paths)
            else:
                pending.append((key, location or None))
        except (OSError, ValueError, sqlite3.IntegrityError):
            failed.append(key)
    if pending:
        # A large channel may have thousands of listings without files.
        with transaction() as db:
            updated = db.executemany("""
                INSERT OR REPLACE INTO pending_storage (video_id, storage_id)
                SELECT ?1, ?2 WHERE NOT EXISTS (SELECT 1 FROM active_imports WHERE video_id = ?1)
                AND NOT EXISTS (SELECT 1 FROM video_merges WHERE source_id = ?1)
            """, pending)
            if updated.rowcount != len(pending):
                raise FormError("The library changed during assignment. Retry to include new files.")
    if failed:
        examples = ", ".join(failed[:3])
        raise FormError(f"Storage changes failed for {len(failed)} of {len(rows)} ({examples}). "
                        "Check the drives, permissions and conflicting folders, then retry.")
    return {"processed": len(rows)}


def move_folder(key, source, destination, location, paths):
    if (source.parent.is_symlink() or source.is_symlink() or not source.is_dir()
            or any(path.is_relative_to(source) for path in paths.values())
            or any(entry.is_symlink() for entry in source.rglob("*"))):
        raise OSError("Invalid source folder")

    def publish(folder):
        with current_app.extensions["library_lock"]:
            renamed = False
            try:
                with transaction() as db:
                    if destination.parent.is_symlink() or destination.is_symlink() or destination.exists():
                        raise FileExistsError
                    db.execute("DELETE FROM video_locations WHERE video_id = ?", (key,))
                    if location:
                        db.execute("INSERT INTO video_locations VALUES (?, ?)", (key, location))
                    folder.rename(destination)
                    renamed = True
            except Exception:
                if renamed:
                    destination.rename(folder)
                raise
            if folder != source:
                shutil.rmtree(source)

    try:
        publish(source)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise

    def snapshot():
        files = {}
        for entry in source.rglob("*"):
            stat = entry.lstat()
            files[entry] = stat.st_size, stat.st_mtime_ns
        return files

    # Keep the source playable and the scan lock free while copying across filesystems.
    with TemporaryDirectory(dir=destination.parent, prefix=".mytube-move-") as temp:
        staged = Path(temp) / source.name
        before = snapshot()
        shutil.copytree(source, staged, symlinks=True)
        if snapshot() != before:
            raise OSError("Folder changed during copy")
        publish(staged)

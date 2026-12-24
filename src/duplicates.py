"""Review duplicate pages while retaining the original provider records."""

from flask import abort, flash, g, redirect, render_template, request, url_for

from .accounts import FormError, database, transaction
from .admin import admin, saved
from .library import VISIBLE_CARDS, cached_image, card, sync_library
from .links import channel_link
from .sources import VIDEO_ID

PAGE_SIZE = 25


def report_duplicate():
    return submit_report(channel=False)


def report_channel():
    return submit_report(channel=True)


def submit_report(*, channel):
    field = "channel_id" if channel else "video_id"
    try:
        return file_report(request.form.get(field, ""), request.form.get("other_id", ""), channel=channel)
    except FormError as exc:
        return {"error": str(exc)}, 400


def file_report(first, second, *, channel):
    if "watch" not in g.permissions:
        abort(403)
    kind = "channel" if channel else "video"
    table = "channel_reports" if channel else "duplicate_reports"
    pair = sorted((first, second))
    if not pair[0] or pair[0] == pair[1] or (not channel and not all(VIDEO_ID.fullmatch(key) for key in pair)):
        raise FormError(f"Choose two different {kind}s.")
    sync_library()
    with transaction() as db:
        if channel:
            query = """
                SELECT count(*) FROM channel_sources WHERE id = page_id AND id IN (?, ?)
                    AND (? OR id IN (SELECT page_id FROM local_channel_pages))
            """
        else:
            query = f"SELECT count(*) FROM library_pages WHERE id IN (?, ?) AND ({VISIBLE_CARDS})"
        count = db.execute(query, (*pair, "download" in g.permissions)).fetchone()[0]
        if count != 2:
            raise FormError(f"Both {kind}s must be available in your library. Reload and try again.")
        inserted = db.execute(f"""
            INSERT INTO {table} (first_id, second_id, reporter) VALUES (?, ?, ?)
            ON CONFLICT(first_id, second_id) DO NOTHING
        """, (*pair, g.user["id"])).rowcount
    return {"reported": bool(inserted)}


def comparison_cards(db, reports, kind):
    keys = {r[field] for r in reports if r["kind"] == kind for field in ("first_id", "second_id")}
    if not keys:
        return {}
    marks = ",".join("?" for _ in keys)
    if kind == "video":
        return {row["id"]: dict(card(row), uploaded=row["uploaded"]) for row in db.execute(f"""
            SELECT c.*, date(c.timestamp, 'unixepoch') AS uploaded
            FROM video_cards c WHERE c.id IN ({marks})
        """, tuple(keys))}
    cards = {}
    for row in db.execute(f"""
        SELECT c.id, c.name, c.handle, c.subscribers,
               EXISTS (SELECT 1 FROM thumbnails WHERE id = c.id) AS avatar,
               (SELECT count(*) FROM library_pages WHERE ({VISIBLE_CARDS}) AND channel_id IN (
                   SELECT id FROM channel_sources WHERE page_id = c.id)) AS total
        FROM channels c WHERE c.id IN ({marks})
    """, (True, *keys)):
        key = row["id"]
        cards[key] = dict(row, title=row["name"], url=channel_link(key),
                          thumbnail=cached_image(key) if row["avatar"] else None)
    return cards


@admin.get("/duplicates")
def duplicates():
    page = request.args.get("page", 1, type=int)
    if not 1 <= page <= 10**9:
        abort(400)
    reports, more = pending_reports(PAGE_SIZE, (page - 1) * PAGE_SIZE)
    return render_template("duplicates.html", reports=reports, page=page, more=more)


def pending_reports(limit, offset):
    sync_library()
    db = database()
    # Use one snapshot for the queue and both sets of comparison cards.
    with db:
        db.execute("BEGIN")
        rows = db.execute("""
            SELECT r.*, u.username FROM (
                SELECT 'video' AS kind, id, first_id, second_id, created, reporter
                FROM duplicate_reports WHERE NOT dismissed
                UNION ALL
                SELECT 'channel', id, first_id, second_id, created, reporter
                FROM channel_reports WHERE NOT dismissed
            ) r LEFT JOIN users u ON u.id = r.reporter
            ORDER BY r.created, r.kind, r.id LIMIT ? OFFSET ?
        """, (limit + 1, offset)).fetchall()
        reports = [dict(row) for row in rows[:limit]]
        cards = {kind: comparison_cards(db, reports, kind) for kind in ("channel", "video")}
        for report in reports:
            group = cards[report["kind"]]
            report["pages"] = [group[report["first_id"]], group[report["second_id"]]]
    return reports, len(rows) > limit


@admin.post("/duplicates/channels/<int:report_id>")
def review_channel(report_id):
    return review_duplicate(report_id, channel=True)


@admin.post("/duplicates/<int:report_id>")
def review_duplicate(report_id, channel=False):
    if report_id >= 2**63:
        abort(404)
    sync_library()
    try:
        message = review_report(report_id, request.form.get("decision"), request.form.get("keep"), channel=channel)
    except FormError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.duplicates"))
    return saved("duplicates", message)


def review_report(report_id, decision, keep, *, channel):
    table = "channel_reports" if channel else "duplicate_reports"
    allowed = ("dismiss", "combined", "tabs") if channel else ("dismiss", "merge")
    if decision not in allowed:
        abort(400)
    with transaction() as db:
        report = db.execute(f"""
            SELECT first_id, second_id FROM {table} WHERE id = ? AND NOT dismissed
        """, (report_id,)).fetchone()
        if not report:
            raise FormError("This report has already changed. Review the remaining reports.")
        if decision == "dismiss":
            db.execute(f"UPDATE {table} SET dismissed = 1, reporter = NULL WHERE id = ?", (report_id,))
            return "Report dismissed. Both pages are still available."
        if keep not in tuple(report):
            abort(400)
        other = report[1] if keep == report[0] else report[0]
        if channel:
            # A later merge gives every member of both groups the new layout.
            db.execute("UPDATE channel_merges SET kept_id = ?, mode = ? WHERE kept_id IN (?, ?)",
                       (keep, decision, keep, other))
            db.execute("INSERT INTO channel_merges (source_id, kept_id, mode) VALUES (?, ?, ?)",
                       (other, keep, decision))
        else:
            merge_videos(db, keep, other)

        # Refile overlapping reports under fresh IDs so stale review forms cannot
        # merge a different pair. An existing report or dismissal takes precedence.
        db.execute(f"""
            INSERT INTO {table} (first_id, second_id, reporter, created)
            SELECT min(:keep, partner), max(:keep, partner), reporter, created FROM (
                SELECT CASE WHEN first_id = :other THEN second_id ELSE first_id END AS partner,
                       reporter, created
                FROM {table} WHERE NOT dismissed AND :other IN (first_id, second_id)
            ) WHERE partner != :keep
            ON CONFLICT(first_id, second_id) DO NOTHING
        """, {"keep": keep, "other": other})
        db.execute(f"DELETE FROM {table} WHERE ? IN (first_id, second_id)", (other,))
    return ("Channels" if channel else "Videos") + " merged. Old links now open the kept page."


def merge_videos(db, keep, other):
    pages = dict(db.execute("SELECT id, original FROM library_pages WHERE id IN (?, ?)", (keep, other)))
    if len(pages) != 2:
        raise FormError("The pages have changed. Review the remaining reports.")
    if pages[other] and not pages[keep]:
        raise FormError("Download the page you want to keep first so everyone can still watch it.")

    db.execute("UPDATE video_merges SET kept_id = ? WHERE kept_id = ?", (keep, other))
    db.execute("INSERT INTO video_merges (source_id, kept_id) VALUES (?, ?)", (other, keep))
    db.execute("UPDATE playlist_items SET video_id = ? WHERE video_id = ?", (keep, other))
    db.execute("UPDATE clips SET video_id = ? WHERE video_id = ?", (keep, other))

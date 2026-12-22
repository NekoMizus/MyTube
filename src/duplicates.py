"""Review duplicate library pages while retaining each upload's source records."""

from flask import abort, flash, g, redirect, render_template, request, url_for

from .accounts import FormError, database, transaction
from .admin import admin, saved
from .library import VISIBLE_CARDS, card, sync_library
from .sources import VIDEO_ID

PAGE_SIZE = 25


def report_duplicate():
    if "watch" not in g.permissions:
        abort(403)
    pair = sorted(request.form.get(name, "") for name in ("video_id", "other_id"))
    if pair[0] == pair[1] or not all(VIDEO_ID.fullmatch(key) for key in pair):
        return {"error": "Choose two different videos."}, 400
    sync_library()
    with transaction() as db:
        count = db.execute(f"""
            SELECT count(*) FROM library_pages WHERE id IN (?, ?) AND ({VISIBLE_CARDS})
        """, (*pair, "download" in g.permissions)).fetchone()[0]
        if count != 2:
            return {"error": "Both videos must be available in your library. Reload and try again."}, 400
        inserted = db.execute("""
            INSERT INTO duplicate_reports (first_id, second_id, reporter) VALUES (?, ?, ?)
            ON CONFLICT(first_id, second_id) DO NOTHING
        """, (*pair, g.user["id"])).rowcount
    return {"reported": bool(inserted)}


@admin.get("/duplicates")
def duplicates():
    sync_library()
    page = request.args.get("page", 1, type=int)
    if not 1 <= page <= 10**9:
        abort(400)
    rows = database().execute("""
        WITH pending AS (
            SELECT * FROM duplicate_reports WHERE NOT dismissed ORDER BY id LIMIT ? OFFSET ?
        )
        SELECT r.id AS report_id, r.created, u.username, c.*,
               date(c.timestamp, 'unixepoch') AS uploaded
        FROM pending r JOIN video_cards c ON c.id IN (r.first_id, r.second_id)
        LEFT JOIN users u ON u.id = r.reporter
        ORDER BY r.id, c.original IS NULL, c.id
    """, (PAGE_SIZE + 1, (page - 1) * PAGE_SIZE))
    reports = {}
    for row in rows:
        key = row["report_id"]
        report = reports.setdefault(key, {"id": key, "created": row["created"], "username": row["username"],
                                          "videos": []})
        report["videos"].append(dict(card(row), uploaded=row["uploaded"]))
    return render_template("duplicates.html", reports=list(reports.values())[:PAGE_SIZE], page=page,
                           more=len(reports) > PAGE_SIZE)


@admin.post("/duplicates/<int:report_id>")
def review_duplicate(report_id):
    if report_id >= 2**63:
        abort(404)
    sync_library()
    try:
        message = review_report(report_id, request.form.get("decision"), request.form.get("keep"))
    except FormError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.duplicates"))
    return saved("duplicates", message)


def review_report(report_id, decision, keep):
    if decision not in ("dismiss", "merge"):
        abort(400)
    with transaction() as db:
        report = db.execute("""
            SELECT first_id, second_id FROM duplicate_reports WHERE id = ? AND NOT dismissed
        """, (report_id,)).fetchone()
        if not report:
            raise FormError("This report has already changed. Review the remaining reports.")
        if decision == "dismiss":
            db.execute("UPDATE duplicate_reports SET dismissed = 1, reporter = NULL WHERE id = ?", (report_id,))
            return "Report dismissed. Both pages are still available."
        if keep not in tuple(report):
            abort(400)
        other = report[1] if keep == report[0] else report[0]
        pages = dict(db.execute("SELECT id, original FROM library_pages WHERE id IN (?, ?)", (keep, other)))
        if len(pages) != 2:
            raise FormError("The pages have changed. Review the remaining reports.")
        if pages[other] and not pages[keep]:
            raise FormError("Download the page you want to keep first so everyone can still watch it.")

        db.execute("UPDATE video_merges SET kept_id = ? WHERE kept_id = ?", (keep, other))
        db.execute("INSERT INTO video_merges (source_id, kept_id) VALUES (?, ?)", (other, keep))
        db.execute("UPDATE playlist_items SET video_id = ? WHERE video_id = ?", (keep, other))

        # Refile overlapping reports under fresh IDs so stale review forms cannot
        # merge a different pair. An existing report or dismissal takes precedence.
        db.execute("""
            INSERT INTO duplicate_reports (first_id, second_id, reporter, created)
            SELECT min(:keep, partner), max(:keep, partner), reporter, created FROM (
                SELECT CASE WHEN first_id = :other THEN second_id ELSE first_id END AS partner,
                       reporter, created
                FROM duplicate_reports WHERE NOT dismissed AND :other IN (first_id, second_id)
            ) WHERE partner != :keep
            ON CONFLICT(first_id, second_id) DO NOTHING
        """, {"keep": keep, "other": other})
        db.execute("DELETE FROM duplicate_reports WHERE ? IN (first_id, second_id)", (other,))
    return "Videos merged. Old links now open the kept page."

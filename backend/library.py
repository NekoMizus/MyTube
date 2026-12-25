"""Build the public Home and Watch data from the shared SQLite catalog."""

import json
from itertools import chain, islice
from pathlib import Path
from threading import Lock

from flask import abort, current_app, g, url_for

from .accounts import database, transaction
from .catalog import (AUDIO, CAPTIONS, COMMENT_FLAGS, QUALITY, SUMMARY, import_library,
                      import_video, modified)
from .features import attach_features, watch_terms
from .links import watch_link
from .recommendations import filter_suggestions, visible_suggestions
from .rules import effective
from .sources import folder_name, remote_thumbnail
from .storage import repair_merged_storage, storage_paths, video_folder
from .youniverse import seed_cards, seeded_listing, title_matches

EXTRAS = Path(__file__).resolve().parents[1] / "src" / "extras"


def init_library(app):
    app.extensions["library_lock"] = Lock()
    with app.app_context():
        database().executescript(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
        with transaction() as db:
            if not any(row["name"] == "is_short" for row in db.execute("PRAGMA table_info(videos)")):
                db.execute("ALTER TABLE videos ADD COLUMN is_short INTEGER")
            if not any(row["name"] == "playback_time" for row in db.execute("PRAGMA table_info(comments)")):
                db.execute("ALTER TABLE comments ADD COLUMN playback_time REAL")
            if not any(row["name"] == "live_chat" for row in db.execute("PRAGMA table_info(imports)")):
                db.execute("ALTER TABLE imports ADD COLUMN live_chat INTEGER DEFAULT -1")
        sync_library(force=True)
        repair_merged_storage()

    @app.cli.command("import-library")
    def import_downloads():
        """Index manual downloads and changes to existing playback files."""
        sync_library(force=True)
        count = database().execute("SELECT count(*) FROM active_imports").fetchone()[0]
        print(f"Indexed {count} video folders.")


def sync_library(*, force=False):
    """Index manual downloads on startup and when new folders appear."""
    roots = storage_paths()
    state = current_app.extensions
    with state["library_lock"]:
        stamp = [(key, root, modified(root)) for key, root in roots.items()]
        if force or state.get("library_stamp") != stamp:
            import_library(roots, EXTRAS)
            state["library_stamp"] = stamp


def index_download(folder, info=None, *, comment_update=None):
    with current_app.extensions["library_lock"]:
        # A queued move can finish between a watch request's lookup and this lock.
        if not folder.is_dir():
            return
        locations = {path: key for key, path in storage_paths().items()}
        import_video(folder, EXTRAS, info=info, location=locations[folder.parent], comment_update=comment_update)


def refresh_playback(video_id):
    try:
        folder = video_folder(video_id)
    except ValueError:
        abort(404)
    if folder.is_dir():
        index_download(folder)


def media_url(video_id, filename=None):
    return g.media_link(video_id, filename or "preview")


def cached_image(key):
    return g.media_link(key, "artwork")


def preview_filename(video_id):
    """Prefer the lowest resolution already prepared for this download."""
    db = database()
    row = db.execute("SELECT original, height FROM videos WHERE id = ?", (video_id,)).fetchone()
    if not row or not row["original"]:
        return None
    filename, height = row["original"], row["height"] or float("inf")
    prefix = folder_name(video_id) + "."
    for name, in db.execute("SELECT filename FROM video_files WHERE video_id = ?", (video_id,)):
        match = QUALITY.fullmatch(name.removeprefix(prefix))
        if match and int(match[1]) < height:
            filename, height = name, int(match[1])
    return filename


def video_thumbnail(key, row):
    if row["cached_thumbnail"] and (not row["thumbnail"] or row["thumbnail"].endswith(".poster.webp")):
        return cached_image(key)
    if row["thumbnail"]:
        return media_url(key, row["thumbnail"])
    return remote_thumbnail(key) if key and not row["original"] else ""


def card(row, *, suggestion=False):
    item = {key: row[key] for key in SUMMARY if row[key] is not None}
    if "channel_is_verified" in item:
        item["channel_is_verified"] = bool(item["channel_is_verified"])
    key = row["id"]
    local = not suggestion and bool(row["original"])
    item.update(id=key, url=watch_link(key), local=local)
    if "is_short" in row.keys() and row["is_short"]:
        item["is_short"] = True
    item["title"] = item.get("title") or key
    if row["channel_id"]:
        item["channel_id"] = row["channel_id"]
    creator = item.get("channel") or item.get("uploader_id") or item.get("channel_id")
    if not creator:
        item["unknown_channel"] = True
    item["channel"] = creator or ("Local video" if local else "Nico" if key.startswith("nv:") else "YouTube")
    if suggestion:
        if row["details"]:
            item.update(json.loads(row["details"]))
        item["thumbnail"] = media_url(row["video_id"], row["thumbnail"]) if row["thumbnail"] else remote_thumbnail(key)
        return item
    if row["channel_follower_count"] is not None:
        item["channel_follower_count"] = row["channel_follower_count"]
    if row["cached_avatar"]:
        item["avatar"] = cached_image(row["channel_id"])
    elif row["avatar"]:
        item["avatar"] = media_url(key, row["avatar"])
    if row["list_position"] is not None:
        item["list_position"] = row["list_position"]
    item["thumbnail"] = video_thumbnail(key, row)
    return item


def related_listing(db, video_id):
    return db.execute("""
        SELECT * FROM library_related WHERE id = ?
        ORDER BY thumbnail IS NULL, channel_id IS NULL, details IS NULL LIMIT 1
    """, (video_id,)).fetchone()


def preview_card(db, video_id):
    """Reuse a suggestion or batch listing without adding it to the library on GET."""
    if row := related_listing(db, video_id):
        return card(row, suggestion=True)
    seed = seeded_listing(video_id)
    if seed:
        fields = (*SUMMARY, "id", "channel_id", "tags", "like_count", "description")
        item = {key: seed[key] for key in fields if seed.get(key) is not None}
        item.setdefault("channel", item["channel_id"])
        item["thumbnail"] = remote_thumbnail(video_id)
    else:
        item = {"id": video_id, "title": video_id, "unknown_channel": True,
                "channel": "Nico" if video_id.startswith("nv:") else "YouTube", "thumbnail": ""}
    return dict(item, url=watch_link(video_id), local=False)


VISIBLE_CARDS = """
    original IS NOT NULL OR (? AND (has_info OR list_position IS NOT NULL OR EXISTS (
        SELECT 1 FROM playlist_items WHERE video_id = library_pages.id)
        OR id IN (SELECT kept_id FROM video_merges)))
"""

VISIBLE_CHANNELS = """
    ? OR (page_id IN (SELECT page_id FROM local_channel_pages) AND
    (id = page_id OR EXISTS (SELECT 1 FROM videos WHERE channel_id = c.id AND original IS NOT NULL)))
"""


LIBRARY_ORDER = "original IS NULL, list_position IS NOT NULL, list_position, id"


def library_cards(allow_download, *, channel=None, provider=None, downloaded=None, short=None, ids=None,
                  limit=-1, offset=0):
    db = database()
    filters = []
    params = [allow_download]
    if ids is not None:
        filters.append("id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(list(ids)))
    if channel is not None:
        filters.append("channel_id IN (SELECT id FROM channel_sources WHERE page_id = ?)")
        params.append(channel)
    if provider is not None:
        filters.append("(id LIKE 'nv:%') = ?")
        params.append(provider == "nico")
    if downloaded is not None:
        filters.append("(original IS NOT NULL) = ?")
        params.append(downloaded)
    if short is not None:
        filters.append("coalesce(is_short, 0) = ?")
        params.append(short)
    conditions = "".join(" AND " + f for f in filters)
    return db.execute(f"""
        SELECT *, (SELECT is_short FROM videos WHERE id = library_pages.id) AS is_short
        FROM library_pages WHERE ({VISIBLE_CARDS}) {conditions}
        ORDER BY {LIBRARY_ORDER} LIMIT ? OFFSET ?
    """, (*params, limit, offset))


def search_keys(db, query, allow_download, offset, limit):
    """Page distinct matches in source priority order, without collecting skipped IDs."""
    words = query.casefold().split()

    def matches(*fields):
        value = " ".join(filter(None, fields)).casefold()
        return all(word in value for word in words)

    db.create_function("matches_query", 5, matches, deterministic=True)
    # Match either upload but show only the kept page. Allow indexed lookups
    # against earlier sources so SQLite can stop as soon as the page is full.
    local = f"""
        WITH local AS NOT MATERIALIZED (
            SELECT id, original, list_position FROM library_pages WHERE ({VISIBLE_CARDS})
            AND (matches_query(title, channel, topic, id, uploader_id) OR id IN (
                SELECT m.kept_id FROM video_merges m JOIN video_cards c ON c.id = m.source_id
                WHERE matches_query(c.title, c.channel, c.topic, c.id, c.uploader_id)))
        )
    """
    first = f"SELECT 'local', id, NULL, NULL FROM (SELECT id FROM local ORDER BY {LIBRARY_ORDER})"
    if not allow_download:
        return db.execute(local + first + " LIMIT ? OFFSET ?", (False, limit, offset))

    # One word can come from the creator and the rest from the title or topic.
    # The imported query still checks all words against the displayed fields.
    titles, params = title_matches(query)
    # SQLite LIKE folds ASCII only. Keep the common path entirely in SQLite.
    if not query.isascii():
        db.create_function("casefold", 1, str.casefold, deterministic=True)
    name = "name" if query.isascii() else "casefold(name)"
    creator_terms = ["%" + word + "%" for word in words]
    creator_match = " OR ".join(f"{name} LIKE ?" for _ in creator_terms)
    return db.execute(local + f""",
        imported AS NOT MATERIALIZED (
            SELECT s.id, s.sequence, s.channel_id FROM seed_videos s
            LEFT JOIN seed_channels sc ON sc.id = s.channel_id
            LEFT JOIN channels c ON c.id = s.channel_id
            WHERE s.id NOT IN (SELECT source_id FROM video_merges)
            AND NOT EXISTS (SELECT 1 FROM local WHERE id = s.id)
            AND matches_query(s.title, coalesce(c.name, sc.name, s.channel_id), s.topic, s.id, NULL)
        ),
        exact AS (SELECT id FROM imported WHERE id = ?),
        titles(seq) AS NOT MATERIALIZED ({titles}),
        creators AS (SELECT id FROM seed_channels WHERE {creator_match}
                     UNION SELECT id FROM channels WHERE {creator_match}),
        suggestions AS NOT MATERIALIZED (
            SELECT video_id, position, id FROM library_related
            WHERE matches_query(title, channel, topic, id, uploader_id)
        )
        {first}
        UNION ALL
        SELECT 'seed', id, NULL, NULL FROM exact
        UNION ALL
        SELECT 'seed', id, NULL, NULL FROM (
            SELECT s.id FROM imported s JOIN titles t ON t.seq = s.sequence
            WHERE s.id NOT IN exact ORDER BY t.seq
        )
        UNION ALL
        SELECT 'seed', id, NULL, NULL FROM (
            SELECT s.id FROM imported s WHERE s.id NOT IN exact AND s.channel_id IN creators
            AND (NOT EXISTS (SELECT 1 FROM titles) OR NOT EXISTS (SELECT 1 FROM titles WHERE seq = s.sequence))
            ORDER BY s.channel_id, s.sequence
        )
        UNION ALL
        SELECT 'related', id, video_id, position FROM (
            SELECT r.* FROM suggestions r WHERE NOT EXISTS (SELECT 1 FROM local WHERE id = r.id)
            AND NOT EXISTS (SELECT 1 FROM imported s WHERE s.id = r.id AND
                (s.id IN exact OR s.channel_id IN creators OR EXISTS (SELECT 1 FROM titles WHERE seq = s.sequence)))
            AND NOT EXISTS (SELECT 1 FROM suggestions a WHERE a.id = r.id
                AND (a.video_id, a.position) < (r.video_id, r.position))
            ORDER BY r.video_id, r.position
        )
        LIMIT ? OFFSET ?
    """, (True, query, *params, *creator_terms, *creator_terms, limit, offset))


def search_library(query, allow_download, offset=0, size=24):
    """Expand just the requested page into cards from the same database snapshot."""
    sync_library()
    with database() as db:
        db.execute("BEGIN")
        keys = search_keys(db, query, allow_download, offset, size + 1).fetchall()
        # Historical names can match a download even after its title changes.
        page = keys[:size]
        ids = [key for _, key, _, _ in page]
        items = {row["id"]: card(row) for row in library_cards(allow_download, ids=ids)}
        seeds = [key for source, key, _, _ in page if source == "seed" and key not in items]
        related = [(video, pos) for source, key, video, pos in page if source == "related" and key not in items]
        if seeds:
            for item in seed_cards(ids=seeds):
                items[item["id"]] = item
        if related:
            for row in db.execute("""
                SELECT * FROM library_related WHERE (video_id, position) IN (
                    SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?))
            """, (json.dumps(related),)):
                items[row["id"]] = card(row, suggestion=True)
        return {"videos": [items[key] for key in ids], "more": len(keys) > size}


def creator_aliases(handles):
    """Join handle-only suggestions to known channels without guessing from display names."""
    ids = {}
    for key, handle in handles.items():
        if handle.startswith("@"):
            alias = handle.casefold()
            if ids.setdefault(alias, key) != key:
                ids[alias] = None

    def resolve(item):
        handle = item.get("uploader_id")
        if handle and not item.get("channel_id") and (key := ids.get(handle.casefold())):
            item["channel_id"] = key
        elif not handle and (handle := handles.get(item.get("channel_id"))):
            item["uploader_id"] = handle
        return item
    return resolve


def resolve_creators(items, profiles):
    handles = {}
    for profile in profiles:
        for row in profile.get("sources", [profile]):
            if row["uploader_id"]:
                handles[row["channel_id"]] = row["uploader_id"]
    for item in items:
        if item.get("channel_id") and item.get("uploader_id"):
            handles.setdefault(item["channel_id"], item["uploader_id"])
    resolve = creator_aliases(handles)
    for item in items:
        resolve(item)


def channel_profiles(allow_download, channel=None, *, page_ids=None):
    """Return sidebar links, including profile details only for Home and channel pages."""
    def source_summary(item):
        return {field: item[field] for field in ("channel_id", "channel", "uploader_id", "listed") if field in item}

    channels = {}
    selected = ""
    params = [channel, channel, allow_download]
    if page_ids is not None:
        # Page the kept IDs, then include their merged sources in the same response.
        selected = """AND id IN (SELECT value FROM json_each(?)
                         UNION ALL SELECT source_id FROM channel_merges WHERE kept_id IN
                         (SELECT value FROM json_each(?)))"""
        params.extend([json.dumps(page_ids)] * 2)
    for row in database().execute(f"""
        SELECT id, page_id, mode, name, handle, subscribers, verified, metadata_updated, videos_updated,
               CASE WHEN id = ? OR handle = ? THEN description END AS description,
               EXISTS (SELECT 1 FROM thumbnails WHERE id = c.id) AS cached_avatar,
               EXISTS (SELECT 1 FROM thumbnails WHERE id = 'banner:' || c.id) AS cached_banner
        FROM channel_sources c
        WHERE ({VISIBLE_CHANNELS}) {selected}
        ORDER BY id != page_id, name COLLATE NOCASE, id
    """, params):
        profile = {"channel_id": row["id"], "channel": row["name"], "uploader_id": row["handle"]}
        if channel is not None:
            profile.update(channel_follower_count=row["subscribers"], channel_is_verified=bool(row["verified"]),
                           description=row["description"], listed=row["videos_updated"] is not None,
                           profile_loaded=bool(row["metadata_updated"]))
            if row["cached_banner"]:
                profile["banner"] = cached_image("banner:" + row["id"])
        if row["cached_avatar"]:
            profile["avatar"] = cached_image(row["id"])
        if row["id"] == row["page_id"]:
            channels[row["id"]] = profile
        else:
            page = channels[row["page_id"]]
            if "sources" not in page:
                page["sources"] = [source_summary(page)]
                page["layout"] = row["mode"]
            page["sources"].append(source_summary(profile))
    return list(channels.values())


def sidebar_data(allow_download):
    """Supply channel links on pages without a feed, including older downloads without channel IDs."""
    profiles = channel_profiles(allow_download)
    creators = []
    for row in database().execute(f"""
        SELECT channel_id, channel, uploader_id, min(id) FILTER (WHERE avatar IS NOT NULL) AS photo
        FROM library_pages
        WHERE ({VISIBLE_CARDS}) AND (channel_id IS NULL OR avatar IS NOT NULL)
          AND (channel IS NOT NULL OR uploader_id IS NOT NULL)
        GROUP BY channel_id, channel, uploader_id
        ORDER BY min(id)
    """, (allow_download,)):
        item = {"channel": row["channel"] or row["uploader_id"], "uploader_id": row["uploader_id"],
                "channel_id": row["channel_id"]}
        if row["photo"]:
            item["avatar"] = media_url(row["photo"], "channel.jpg")
        creators.append(item)
    resolve_creators(creators, profiles)
    return {"channels": profiles, "creators": creators}


def home_data(*, allow_download, channel="", feed=None):
    sync_library()
    channels = channel_profiles(allow_download, channel)
    items = {row["id"]: card(row) for row in library_cards(allow_download)}
    if feed == "downloads" and not channel and g.admin:
        # Only folders outside the default library have a recorded location.
        labeled = {key for key, in database().execute("SELECT video_id FROM video_locations")}
        for key, item in items.items():
            if item["local"]:
                item["unlabeled"] = key not in labeled
    if allow_download:
        sources = next((c["sources"] for c in channels if "sources" in c
                        and channel in (c["channel_id"], c["uploader_id"])), None)
        for key in ([s["channel_id"] for s in sources] if sources else [channel]):
            for item in seed_cards(key):
                items.setdefault(item["id"], item)
        for row in database().execute("SELECT * FROM library_related ORDER BY video_id, position"):
            if row["id"] not in items:
                items[row["id"]] = card(row, suggestion=True)

    videos = list(items.values())
    resolve_creators(videos, channels)
    if not channel and feed not in ("history", "downloads", "subscriptions", "saved", "liked"):
        videos = filter_suggestions(videos)
        attach_features(videos)
    return {"videos": videos, "channels": channels, "filtered": bool(items) and not videos}


def library_choices(allow_download):
    """Fetch small text-only entries for explicit Watch menus, separately from recommendations."""
    sync_library()
    fields = ("id", "channel", "uploader_id", "channel_id", "topic", "timestamp")
    for row in library_cards(allow_download):
        yield {**{field: row[field] for field in fields if row[field] is not None},
               **({"is_short": True} if row["is_short"] else {}),
               "title": row["title"] or row["id"], "local": bool(row["original"]),
               "url": watch_link(row["id"])}


def canonical_id(db, video_id):
    row = db.execute("SELECT kept_id FROM video_merges WHERE source_id = ?", (video_id,)).fetchone()
    return row[0] if row else video_id


def first_video(*, refresh=True):
    query = "SELECT min(id) FROM library_pages WHERE original IS NOT NULL"
    video_id = database().execute(query).fetchone()[0]
    if video_id is None and refresh:
        # A manual download may have finished inside a previously empty folder.
        sync_library(force=True)
        video_id = database().execute(query).fetchone()[0]
    return video_id


def read_comments(video_id, limit=-1, offset=0):
    comments = []
    for row in database().execute("""
        SELECT * FROM comments WHERE video_id = ? ORDER BY position LIMIT ? OFFSET ?
    """, (video_id, limit, offset)):
        comments.append({key: bool(row[key]) if key in COMMENT_FLAGS else row[key]
                         for key in row.keys() if key not in ("position", "video_id") and row[key] is not None})
    return comments


WATCH_FIELDS = """
    SELECT c.*, v.description, v.like_count, v.fps, v.height, v.language, v.is_short, d.tags, d.comment_count
    FROM video_cards c JOIN videos v USING (id) LEFT JOIN video_details d ON d.video_id = v.id
"""


def watch_card(row):
    item = card(row)
    for key in ("description", "like_count", "fps", "height", "language", "comment_count"):
        if row[key] is not None:
            item[key] = row[key]
    if row["tags"]:
        item["tags"] = json.loads(row["tags"])
    return item


def chapters(video_id):
    return [dict(row) for row in database().execute("""
        SELECT title, start_time, end_time FROM chapters WHERE video_id = ? ORDER BY position
    """, (video_id,))]


def watch_data(video_id, *, allow_download, allow_comments, player_only=False, short=False):
    db = database()
    row = db.execute(WATCH_FIELDS + " WHERE c.id = ?", (video_id,)).fetchone()
    if not allow_download and (not row or not row["original"]):
        return None
    current = watch_card(row) if row else preview_card(db, video_id)
    files = {name: media_url(video_id, name) for name, in db.execute(
        "SELECT filename FROM video_files WHERE video_id = ? ORDER BY filename", (video_id,))}
    prefix = folder_name(video_id) + "."
    current["poster"] = files.get(prefix + "poster.webp", current["thumbnail"])
    current["previews"] = files.get(prefix + "previews.jpg")
    sources, tracks, audio = [], [], []
    if current["local"]:
        sources.append({"height": row["height"], "url": media_url(video_id, row["original"])})
    for name, url in files.items():
        suffix = name.removeprefix(prefix)
        if current["local"] and (match := QUALITY.fullmatch(suffix)):
            sources.append({"height": int(match[1]), "url": url})
        elif match := CAPTIONS.fullmatch(suffix):
            tracks.append({"lang": match[2], "dub": bool(match[1]), "url": url})
        elif match := AUDIO.fullmatch(suffix):
            audio.append({"lang": match[1], "url": url})
    data = {"video": current, "sources": sources, "tracks": tracks, "audio": audio,
            "has_info": bool(row and row["has_info"])}
    if player_only:
        # The details are already on screen. Avoid resending comments and recommendations.
        return data
    if short:
        data["comments"] = read_comments(video_id) if allow_comments else []
        return data
    data["alternates"] = []
    for source in db.execute(WATCH_FIELDS + """
        JOIN video_merges m ON m.source_id = c.id WHERE m.kept_id = ? ORDER BY c.id
    """, (video_id,)):
        alternate = watch_card(source)
        if not allow_download and not alternate["local"]:
            # A listing's thumbnail may be remote or require download access.
            alternate.pop("thumbnail", None)
            alternate.pop("avatar", None)
        data["alternates"].append(alternate)
    current["chapters"] = chapters(video_id)
    current["versions"] = []
    current["growth"] = []
    for version in db.execute("""
        SELECT recorded, snapshot FROM metadata_history WHERE video_id = ? ORDER BY id DESC
    """, (video_id,)):
        fields = json.loads(version["snapshot"])
        description = fields["description"] or ""
        if not current["versions"] or current["versions"][-1]["description"] != description:
            current["versions"].append({"recorded": version["recorded"], "description": description})
        current["growth"].append({"recorded": version["recorded"], "views": fields["view_count"],
                                  "likes": fields["like_count"], "comments": fields["comment_count"]})
    comments = read_comments(video_id) if allow_comments else []
    if allow_comments and db.execute("SELECT 1 FROM chat_replay WHERE video_id = ? LIMIT 1", (video_id,)).fetchone():
        data["chat_url"] = url_for("api.chat", video_id=video_id)
    if not current.get("avatar"):
        current["avatar"] = next((c.get("avatar") for c in comments if c.get("author_is_uploader")), None)
    channels = channel_profiles(allow_download)
    suggestions = watch_suggestions(current, channels, allow_download)
    return {**data, "comments": comments, "related": suggestions, "channels": channels}


def watch_candidates(current, allow_download):
    """Yield direct suggestions first, preferring a library copy of each entry."""
    video_id = current["id"]
    seeds = {}
    if allow_download and current.get("channel_id"):
        for item in seed_cards(current["channel_id"]):
            if item["id"] != video_id:
                seeds[item["id"]] = item

    direct = {}
    for row in database().execute("SELECT * FROM library_related WHERE video_id = ? ORDER BY position", (video_id,)):
        if row["id"] != video_id:
            direct.setdefault(row["id"], row)

    related = {}
    if direct:
        local = {row["id"]: row for row in library_cards(allow_download, ids=direct)}
        for key, row in direct.items():
            seed = seeds.pop(key, None)
            if key in local:
                related[key] = card(local[key])
            elif allow_download:
                related[key] = seed or card(row, suggestion=True)

    def candidates():
        yield from related.values()
        for row in library_cards(allow_download):
            key = row["id"]
            if key != video_id and key not in related:
                seeds.pop(key, None)
                yield card(row)
        yield from seeds.values()

    return related, candidates()


def watch_suggestions(current, channels, allow_download):
    related, rows = watch_candidates(current, allow_download)
    candidates = list(rows)
    resolve_creators([current, *candidates], channels)
    candidates = filter_suggestions(candidates)
    attach_features([current, *candidates], personalized=False)
    terms = watch_terms(current)
    return [item for item in candidates if item["id"] in related or not terms.isdisjoint(watch_terms(item))]


def watch_aliases(current, related, allow_download):
    """Match resolve_creators without loading channel profiles or every video card."""
    db = database()
    handles = dict(db.execute(f"""
        SELECT id, handle FROM channel_sources c WHERE handle != '' AND ({VISIBLE_CHANNELS})
    """, (allow_download,)))
    for item in chain([current], related.values()):
        if item.get("channel_id") and item.get("uploader_id"):
            handles.setdefault(item["channel_id"], item["uploader_id"])
    # Older downloads sometimes supplied a handle before a profile was discovered.
    for key, handle in db.execute(f"""
        SELECT channel_id, uploader_id FROM library_pages WHERE ({VISIBLE_CARDS})
        AND channel_id IN (SELECT id FROM channels WHERE handle IS NULL) AND uploader_id != ''
        ORDER BY {LIBRARY_ORDER}
    """, (allow_download,)):
        handles.setdefault(key, handle)
    return creator_aliases(handles)


def related_page(current, allow_download):
    """The paginated API needs matching summaries, not a full ranking snapshot."""
    related, rows = watch_candidates(current, allow_download)
    resolve = watch_aliases(current, related, allow_download)
    resolve(current)
    rows = visible_suggestions(map(resolve, rows))
    rules = effective()
    while batch := list(islice(rows, 100)):
        # Commenter IDs are local to each batch. Recompute the reference terms with it.
        reference = current.copy()
        attach_features([reference, *batch], personalized=False, terms_only=True, rules=rules)
        terms = watch_terms(reference)
        for item in batch:
            if item["id"] in related or not terms.isdisjoint(watch_terms(item)):
                yield item

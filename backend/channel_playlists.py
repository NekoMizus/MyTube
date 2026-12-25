"""Cache a channel's playlist cards separately from imported playlist contents."""

from urllib.parse import parse_qs, urlsplit

from flask import g
from yt_dlp.extractor.youtube import YoutubeTabIE as BaseTab
from yt_dlp.utils import YoutubeDLError, parse_count, traverse_obj

from .accounts import database, transaction
from .catalog import number, text
from .channels import cache_images, image_url
from .jobs import report_progress
from .library import cached_image, video_thumbnail
from .nico_channels import api as nico_api
from .playlists import NV_LIST, YT_LIST
from .providers import listing_options, metadata, youtube_js
from .yt_worker import Download as YoutubeDL


class YoutubeTabIE(BaseTab):
    def _extract_lockup_view_model(self, model):
        card = super()._extract_lockup_view_model(model)
        if card:
            card["playlist_count"] = traverse_obj(model, (
                "contentImage", "collectionThumbnailViewModel", "primaryThumbnail", "thumbnailViewModel",
                "overlays", ..., (("thumbnailOverlayBadgeViewModel", "thumbnailBadges"),
                                  ("thumbnailBottomOverlayViewModel", "badges")), ...,
                "thumbnailBadgeViewModel", "text", {parse_count}, any))
        return card

    def _shelf_entries_from_content(self, shelf):
        # yt-dlp skips horizontal shelves on Home, including saved playlists.
        horizontal = (shelf.get("content") or {}).get("horizontalListRenderer")
        if horizontal:
            yield from self._grid_entries(horizontal)
        else:
            yield from super()._shelf_entries_from_content(shelf)


def playlist_cards(info, expected_id, *, featured=False):
    if not isinstance(info, dict) or (info.get("channel_id") or info.get("id")) != expected_id:
        raise ValueError("Unexpected channel")
    entries = info.get("entries")
    if not isinstance(entries, list):
        raise ValueError("Incomplete playlist directory")
    cards = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Incomplete playlist card")
        key = text(entry.get("id"))
        if featured or entry.get("url"):
            # Home also links videos, other channels and whole tabs.
            url = urlsplit(text(entry.get("url")) or "")
            if url.path != "/playlist":
                continue
            key = parse_qs(url.query).get("list", [""])[0]
        if entry.get("availability") == "private":
            continue
        if not YT_LIST.fullmatch(key or "") or not text(entry.get("title")):
            raise ValueError("Invalid playlist card")
        cards.setdefault("yt" + key, entry)
    if not featured and not cards and any(item.get("availability") != "private" for item in entries):
        raise ValueError("Unexpected playlist directory")
    return cards


def extract_cards(url, expected_id):
    with YoutubeDL(listing_options("channel", videos=True)) as ydl:
        ydl.add_info_extractor(YoutubeTabIE())

        def tab(name):
            return ydl.extract_info(url + "/" + name, download=False, ie_key="YoutubeTab")

        cards = playlist_cards(tab("playlists"), expected_id)
        try:
            featured = playlist_cards(tab("featured"), expected_id, featured=True)
        except (ValueError, YoutubeDLError):
            # Some channels have no Home tab.
            return cards
        for key, item in featured.items():
            cards.setdefault(key, item)
        return cards


def public_mylists(user_id):
    cards = {}
    page = 1
    while True:
        data = nico_api(f"v1/users/{user_id}/mylists", page=page, pageSize=25)
        previous = len(cards)
        for item in data["mylists"]:
            if item.get("isPublic") is not True:
                continue
            key = str(item["id"])
            if not NV_LIST.fullmatch(key) or not text(item["name"]) or str(item["owner"]["id"]) != user_id:
                raise ValueError("Unexpected Nico mylist")
            cards["nv" + key] = {"title": item["name"], "creator": item["owner"].get("name"),
                                 "playlist_count": item.get("itemsCount")}
        if not data.get("hasNext"):
            return cards
        if len(cards) == previous:
            raise ValueError("Incomplete Nico mylists")
        page += 1


def refresh_playlists(url, action, expected_id):
    report_progress("Finding channel playlists")
    if expected_id.startswith("nv:"):
        cards = public_mylists(expected_id[3:])
    else:
        cards = metadata(lambda: extract_cards(url, expected_id),
                         lambda: playlist_cards(youtube_js("channel", url, action), expected_id))
    with transaction() as db:
        db.execute("DELETE FROM channel_playlists WHERE channel_id = ?", (expected_id,))
        db.executemany("""
            INSERT INTO channel_playlists (channel_id, playlist_id, position, title, creator, video_count)
            VALUES (?, ?, ?, ?, ?, ?)
        """, ((expected_id, key, position, item["title"], text(item.get("creator")),
               number(item.get("playlist_count"))) for position, (key, item) in enumerate(cards.items())))
        db.execute("""
            DELETE FROM thumbnails WHERE id GLOB 'playlist:*'
            AND NOT EXISTS (SELECT 1 FROM channel_playlists WHERE playlist_id = substr(thumbnails.id, 10))
        """)
    images = {"playlist:" + key: item for key, item in cards.items() if image_url(item)}
    pending = [row[0] for row in db.execute("""
        SELECT 'playlist:' || playlist_id FROM channel_playlists c WHERE channel_id = ?
        AND NOT EXISTS (SELECT 1 FROM thumbnails WHERE id = 'playlist:' || c.playlist_id) ORDER BY position
    """, (expected_id,)) if row[0] in images]
    missing = cache_images(pending, images) if pending else 0
    return {"channel_id": expected_id, "playlists": len(cards), "missing": missing}


def directory(channel_id, source, limit, offset):
    """Include imported lists by this creator, even before the first directory refresh."""
    rows = database().execute("""
        WITH sources AS (
            SELECT id, handle FROM channel_sources WHERE page_id = :channel AND (:source IS NULL OR id = :source)
        ), cards AS (
            SELECT playlist_id, title, creator, video_count, position FROM channel_playlists
            WHERE channel_id IN (SELECT id FROM sources)
            UNION ALL
            SELECT id, title, creator, NULL, 2147483647 FROM playlists
            WHERE (source = 'yt' AND (creator_id IN (SELECT id FROM sources)
                   OR creator_id IN (SELECT handle FROM sources WHERE handle LIKE '@%')))
               OR (source = 'nv' AND 'nv:' || creator_id IN (SELECT id FROM sources))
        ), lists AS (
            SELECT playlist_id, title, creator, video_count, min(position) AS position FROM cards GROUP BY playlist_id
        )
        SELECT l.playlist_id AS id, coalesce(p.title, l.title) AS title, coalesce(p.creator, l.creator) AS creator,
               p.id IS NOT NULL AS imported, CASE WHEN p.id IS NULL THEN l.video_count ELSE (
                   SELECT count(*) FROM playlist_items i JOIN videos v ON v.id = i.video_id
                   WHERE i.playlist_id = p.id AND (:download OR v.original IS NOT NULL)) END AS total,
               EXISTS (SELECT 1 FROM thumbnails WHERE id = 'playlist:' || l.playlist_id) AS artwork,
               c.id AS cover_id, c.thumbnail, c.cached_thumbnail, c.original
        FROM lists l LEFT JOIN playlists p ON p.id = l.playlist_id
        LEFT JOIN video_cards c ON c.id = (
            SELECT i.video_id FROM playlist_items i JOIN videos v ON v.id = i.video_id
            WHERE i.playlist_id = p.id AND (:download OR v.original IS NOT NULL) ORDER BY i.position LIMIT 1)
        WHERE :download OR c.original IS NOT NULL
        ORDER BY l.position, l.playlist_id LIMIT :limit OFFSET :offset
    """, {"channel": channel_id, "source": source, "download": "download" in g.permissions,
          "limit": limit, "offset": offset})
    for row in rows:
        cover = (cached_image("playlist:" + row["id"]) if row["artwork"] and "download" in g.permissions
                 else video_thumbnail(row["cover_id"], row) if row["cover_id"] else None)
        yield {"id": row["id"], "title": row["title"], "creator": row["creator"],
               "imported": bool(row["imported"]), "total": row["total"], "cover": cover or None}

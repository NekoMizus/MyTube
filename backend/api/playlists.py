"""Local playlist mutations and ordered views of imported and local lists."""

from flask import abort, g, request, url_for

from ..accounts import database
from ..features import sort_entries
from ..library import sync_library
from ..playlists import (can_edit, create_playlist, creator_link, directory, edit_playlist, get_playlist, mine,
                         order_for, playlist_items, playlist_size, save_order)
from .catalog import summary
from .common import api, body, bounds, error, page, require, video_ids

FIELDS = ("title", "description", "creator", "creator_id", "view_count")


def metadata(row):
    data = {key: row[key] for key in ("id", "source", "revision", *FIELDS)}
    if data["view_count"] is not None and data["view_count"] >= 2**53:
        data["view_count"] = str(data["view_count"])
    writable = "playlists:write" in g.scopes
    return dict(data, editable=writable and can_edit(row),
                can_set_default=writable and (g.admin or can_edit(row)))


@api.get("/v1/playlists")
def playlists():
    limit, offset = bounds()
    sync_library()
    return page(directory(limit + 1, offset), lambda row: dict(metadata(row), total=row["total"],
                                                               cover=row["cover"] or None), sliced=True)


def contents(key, order="source", *, limit=-1, offset=0):
    row = get_playlist(key)
    if not row:
        abort(404)
    personal = order_for(key, g.user["id"])
    shared = order_for(key, 0)
    preference = {"source": None, "mine": personal or shared, "shared": shared}[order]
    items = playlist_items(key, preference, limit=limit, offset=offset)
    total = playlist_size(key) if limit > 0 else len(items)
    if not total and "download" not in g.permissions and row["source"] != "local":
        abort(404)
    return row, items, personal, shared, total


@api.get("/v1/playlists/<key>")
def playlist(key):
    limit, offset = bounds()
    order = request.args.get("order", "mine")
    if order not in ("source", "shared", "mine"):
        abort(400)
    sync_library()
    with database() as db:
        db.execute("BEGIN")
        row, items, personal, shared, total = contents(key, order, limit=limit + 1, offset=offset)
        return dict(metadata(row), total=total, mine=personal["mode"] if personal else "inherit",
                    shared=shared["mode"] if shared else "source", **page(items, summary, sliced=True))


@api.get("/v1/playlists/<key>/snapshot")
def snapshot(key):
    """An editor needs the whole order and the revision from the same read."""
    require("session")
    sync_library()
    with database() as db:
        db.execute("BEGIN")
        row, items, personal, shared, _ = contents(key)
        shared_items = sort_entries(items, shared)
        playback = sort_entries(items, personal) if personal else shared_items
        return dict(metadata(row), creator_url=creator_link(row), items=items,
                    mine=personal["mode"] if personal else "inherit",
                    shared=shared["mode"] if shared else "source",
                    shared_order=[item["entry_id"] for item in shared_items],
                    playback_order=[item["entry_id"] for item in playback])


def values(*fields):
    require("playlists:write")
    request.max_content_length = 1_048_576 if "video_ids" in fields else 65_536
    data = body(*fields)
    if "view_count" in data and type(data["view_count"]) is int:
        data["view_count"] = str(data["view_count"])
    if "video_ids" in data:
        if "video_id" in data:
            abort(400)
        video_ids(data["video_ids"])
    if not data or not all(isinstance(v, str) for k, v in data.items() if k != "video_ids"):
        abort(400)
    return data


@api.post("/v1/playlists")
def create():
    key = create_playlist(values(*FIELDS, "video_id", "video_ids"))
    return metadata(get_playlist(key)), 201, {"Location": url_for(".playlist", key=key)}


@api.patch("/v1/playlists/<key>")
def update(key):
    edit_playlist(key, "metadata", values(*FIELDS))
    return "", 204


@api.delete("/v1/playlists/<key>")
def delete(key):
    require("playlists:write")
    edit_playlist(key, "delete", {})
    return "", 204


@api.post("/v1/playlists/<key>/items")
def add(key):
    data = values("video_id", "video_ids")
    result = edit_playlist(key, "add", data)
    return {"entry_ids" if "video_ids" in data else "entry_id": result}, 201


@api.delete("/v1/playlists/<key>/items/<int:entry_id>")
def remove(key, entry_id):
    require("playlists:write")
    if entry_id >= 2**63:
        abort(404)
    edit_playlist(key, "remove", {"entry_id": entry_id})
    return "", 204


@api.put("/v1/playlists/<key>/order")
def order(key):
    require("playlists:write")
    request.max_content_length = 1_048_576
    data = body("scope", "mode", "revision", "entries")
    if type(data.get("revision")) is not int:
        abort(400)
    result, status = save_order(key, data)
    if status == 409:
        return error(status, result["error"])
    return result, status


@api.get("/v1/me/playlists")
def my_playlists():
    require("playlists:write")
    return mine()

"""Playlist deep links, full editor and fallback form submissions."""

import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..client import FormError, call, collection, segment
from . import legacy_json
from .downloads import submit

playlists = Blueprint("playlists", __name__)
ORIGINS = {"yt": "Downloaded from YouTube", "nv": "Downloaded from Nico", "local": "Locally created"}
METADATA = ("title", "description", "creator", "creator_id", "view_count")


def playlist_key(site, value):
    if not site:
        fields = [name for name in ("p", "yt", "nv") if name in request.args]
        if not fields:
            return None
        if len(fields) != 1 or len(request.args.getlist(fields[0])) != 1:
            abort(400)
        site = fields[0]
        value = request.args[site]
        if site == "p":
            if re.fullmatch(r"local-[0-9a-f]{32}", value):
                return value
            if value.startswith(("yt", "nv")):
                site, value = value[:2], value[2:]
            else:
                site = "yt"
    pattern = r"[a-zA-Z0-9_-]{1,128}" if site == "yt" else r"[0-9]{1,18}"
    if not re.fullmatch(pattern, value):
        abort(404)
    return site + value


@playlists.get("/playlist")
@playlists.get("/playlist/youtube/<value>", defaults={"site": "yt"})
@playlists.get("/playlist/nico/<value>", defaults={"site": "nv"})
def view(site=None, value=None):
    key = playlist_key(site, value)
    display = call("/me/recommendations")["display"]
    if not key:
        return render_template("playlists.html", data={"videos": []}, lists=collection("/playlists")["items"],
                               origins=ORIGINS, recommendation_settings=display)
    playlist = call(f"/playlists/{segment(key)}/snapshot", allow=(404,))
    if not playlist:
        if key.startswith("local-"):
            abort(404)
        if "download" not in g.permissions:
            abort(403)
        return render_template("playlist.html", key=key, data={"videos": []}, recommendation_settings=display)
    if playlist["view_count"] is not None:
        playlist["view_count"] = int(playlist["view_count"])
    manage = playlist["can_set_default"]
    shared = manage and request.args.get("order") == "shared"
    items = {item["entry_id"]: item for item in playlist["items"]}
    playback_items = [items[i] for i in playlist["playback_order"]]
    data = {"source_order": list(items), "shared_order": playlist["shared_order"],
            "videos": [items[i] for i in playlist["shared_order"]] if shared else playback_items}
    return render_template("playlist.html", key=key, playlist=playlist, origin=ORIGINS[playlist["source"]],
                           cover=playlist["items"][0]["thumbnail"] if items else "",
                           mode=playlist["shared" if shared else "mine"], shared=shared,
                           manage=manage, editable=playlist["editable"], creator_link=playlist["creator_url"],
                           data=data, playback_items=playback_items, recommendation_settings=display)


@playlists.post("/playlist/<key>/<action>")
def refresh(key, action):
    if action not in ("discover", "metadata", "videos"):
        abort(404)
    return submit("playlist", playlist_id=key, action=action)


@playlists.post("/playlists/<key>/order")
def order(key):
    call(f"/playlists/{segment(key)}/order", method="PUT", data=legacy_json("entries"))
    return "", 204


@playlists.get("/playlists/mine")
def mine():
    return call("/me/playlists")


@playlists.post("/playlists/new")
def create():
    data = {k: request.form[k] for k in (*METADATA, "video_id") if k in request.form}
    try:
        key = call("/playlists", method="POST", data=data)["id"]
    except FormError as error:
        flash(str(error), "error")
        return redirect(url_for("playlists.view"))
    return redirect(url_for("playlists.view", p=key))


@playlists.post("/playlists/<key>/edit")
def edit(key):
    action = request.form.get("action")
    path = "/playlists/" + segment(key)
    try:
        if action == "delete":
            call(path, method="DELETE")
            return redirect(url_for("playlists.view"))
        if action == "metadata":
            data = {k: request.form[k] for k in METADATA if k in request.form}
            call(path, method="PATCH", data=data)
        elif action == "remove":
            call(path + "/items/" + segment(request.form["entry_id"]), method="DELETE")
        elif action == "add":
            call(path + "/items", method="POST", data={"video_id": request.form.get("video_id", "")})
        else:
            abort(400)
    except FormError as error:
        if request.headers.get("X-MyTube") == "playlist":
            return {"error": str(error)}, 400
        flash(str(error), "error")
    if request.headers.get("X-MyTube") == "playlist":
        return "", 204
    return redirect(url_for("playlists.view", p=key))

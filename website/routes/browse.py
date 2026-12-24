"""Deep links and HTML representations of v1 viewer resources."""

import re
from urllib.parse import urlencode

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..client import call, collection, segment

playback = Blueprint("playback", __name__)
search = Blueprint("search", __name__)
YOUTUBE_ID = re.compile(r"[a-zA-Z0-9_-]{11}")
NICO_ID = re.compile(r"(?:[a-z]{2})?[0-9]{1,18}")
SHORT_URL = re.compile(rf"(?:(?:https?://)?(?:(?:www|m)\.)?youtube\.com)?/shorts/({YOUTUBE_ID.pattern})/?(?:[?#].*)?")


def navigation():
    if "navigation" not in g:
        # Loading account pages should only use the indexed catalog. Library
        # views already refresh it, except when resolving a direct watch link.
        params = {} if request.endpoint in ("watch", "playback.shorts") else {"refresh": "false"}
        g.navigation = call("/navigation", params=params)
    return g.navigation


def sidebar():
    return {key: navigation()[key] for key in ("channels", "creators")}


def init_app(app):
    app.add_template_global(sidebar, "sidebar_channels")
    app.add_template_global(lambda: navigation()["redirects"], "video_redirects")
    app.add_template_global(lambda: navigation()["notifications"], "notification_summary")
    app.add_url_rule("/", view_func=home)
    app.add_url_rule("/watch", view_func=watch)
    app.add_url_rule("/watch/<video_id>/sponsors", view_func=sponsors)
    app.add_url_rule("/watch/<video_id>/chat", view_func=chat_replay)
    app.get("/library/choices")(choices)
    app.get("/library/recommendations")(home_recommendations)
    app.get("/notifications")(notifications)
    app.post("/notifications/read")(read_notifications)
    app.post("/channels/<channel_id>/notifications")(set_bell)
    app.post("/duplicates")(report_duplicate)
    app.post("/duplicates/channels")(report_channel)


def home():
    if query := request.args.get("q", "").strip():
        if match := SHORT_URL.fullmatch(query):
            return redirect(url_for("playback.shorts", video_id=match[1]))
        return results(query)
    channel = request.args.get("channel", "").strip()
    params = {key: request.args[key] for key in ("channel", "source") if key in request.args}
    if request.args.get("feed") in ("history", "downloads", "subscriptions", "saved", "liked"):
        params["feed"] = request.args["feed"]
    data = call("/home", params=params)
    page, source = data.pop("channel"), data.pop("source")
    if page != channel:
        args = request.args.copy()
        args["channel"] = page
        if source:
            args["source"] = source
        else:
            args.pop("source", None)
        return redirect(url_for("home") + "?" + urlencode(list(args.items(multi=True))))
    data.pop("user")
    settings = data.pop("settings")
    filtered = data.pop("filtered")
    blocks = {block["id"]: block for block in settings["block_options"]}
    return render_template("home.html", data=data, filtered=filtered,
                           recommendation_settings=settings, limits=blocks, blocks=blocks,
                           preferences={key + "_mode": item["mode"] for key, item in blocks.items()})


def choices():
    return call("/library/choices")


def home_recommendations():
    return call("/library/recommendations")


def watch():
    if "nv" in request.args:
        key = "nv:" + request.args["nv"]
    elif "v" in request.args:
        key = request.args["v"]
        if match := SHORT_URL.fullmatch(key.strip()):
            return redirect(url_for("playback.shorts", video_id=match[1]))
        if not YOUTUBE_ID.fullmatch(key) and NICO_ID.fullmatch(key):
            key = "nv:" + key
    else:
        key = navigation()["first"]
    if key is None:
        return render_template("empty.html", data={"videos": []})
    if not (YOUTUBE_ID.fullmatch(key) or key.startswith("nv:") and NICO_ID.fullmatch(key[3:])):
        abort(404)
    if kept := navigation()["redirects"].get(key):
        args = request.args.copy()
        args.pop("nv", None)
        args["v"] = kept
        return redirect(url_for("watch") + "?" + urlencode(list(args.items(multi=True))))
    as_json = request.accept_mimetypes.best == "application/json"
    params = {k: request.args[k] for k in ("clip", "list", "entry") if k in request.args}
    if as_json:
        params["mode"] = "player" if request.args.get("player") == "1" else "short" if request.args.get("short") == "1" else "full"
    denied = "download" not in g.permissions and "clip" not in params
    data = call("/watch/" + segment(key), params=params, allow=(404,) if denied else ())
    if not data:
        return render_template("denied.html", message="You can only watch videos already in the library."), 403
    settings = data.pop("settings", None)
    if "chat_url" in data:
        data["chat_url"] = url_for("chat_replay", video_id=key)
    if as_json:
        return data
    data.pop("user")
    return render_template("watch.html", data=data, recommendation_settings=settings,
                           download_id=key if data["needs_download"] else None)


def sponsors(video_id):
    data = call(f"/videos/{segment(video_id)}/sponsors", allow=(502,))
    return data if data else ({"error": "SponsorBlock unavailable."}, 502)


def chat_replay(video_id):
    data = call(f"/videos/{segment(video_id)}/chat", params={"start": request.args.get("start", 0)})
    return {"user": data["user"], "messages": [[row["time"], row["text"]] for row in data["items"]]}


def notifications():
    return call("/notifications")


def read_notifications():
    return call("/notifications/read", method="POST")


def set_bell(channel_id):
    values = request.form.getlist("enabled")
    if values not in (["0"], ["1"]):
        abort(400)
    return call(f"/channels/{segment(channel_id)}/notifications", method="PUT", data={"enabled": values[0] == "1"})


def report_duplicate():
    return report("video")


def report_channel():
    return report("channel")


def report(kind):
    return call("/duplicates", method="POST", data={"kind": kind, "first_id": request.form.get(kind + "_id", ""),
                                                   "second_id": request.form.get("other_id", "")})


@playback.get("/shorts")
@playback.get("/shorts/<video_id>")
def shorts(video_id=None):
    key = video_id or request.args.get("v")
    if key is not None:
        if match := SHORT_URL.fullmatch(key.strip()):
            key = match[1]
        if not YOUTUBE_ID.fullmatch(key):
            abort(404)
        if kept := navigation()["redirects"].get(key):
            if YOUTUBE_ID.fullmatch(kept):
                return redirect(url_for("playback.shorts", video_id=kept))
            return redirect(url_for("watch", v=kept))
    data = call("/shorts", params={"v": key} if key else {})
    data.pop("user")
    settings = data.pop("settings")
    return render_template("shorts.html", data=data, recommendation_settings=settings)


@playback.post("/clips")
def save_clip():
    times = [request.form.get(field, "") for field in ("start_ms", "end_ms")]
    if not all(re.fullmatch(r"[0-9]{1,12}", value) for value in times):
        abort(400)
    clip = call("/clips", method="POST", data={"video_id": request.form.get("video_id", ""),
                "name": request.form.get("name", ""), "start_ms": int(times[0]), "end_ms": int(times[1])})
    return {"url": clip["url"]}, 201


@playback.get("/clips")
def clips():
    return render_template("clips.html", clips=collection("/clips")["items"], data={},
                           recommendation_settings=call("/me/recommendations")["display"])


@playback.post("/clips/<token>/delete")
def delete_clip(token):
    call("/clips/" + segment(token), method="DELETE")
    return redirect(url_for("playback.clips"))


@playback.get("/watch/<video_id>/stats")
def stats(video_id):
    return call(f"/videos/{segment(video_id)}/stats", params={k: request.args[k] for k in ("file", "dub") if k in request.args})


@search.route("/settings/search", methods=["GET", "POST"])
def preferences():
    if request.method == "POST":
        call("/me/search", method="PUT", data={"layout": request.form.get("layout")})
        flash("Search layout saved.")
        return redirect(url_for("search.preferences"))
    settings = call("/me/search")
    layouts = {key: (entry["label"], entry["description"]) for key, entry in settings["layouts"].items()}
    return render_template("search-settings.html", layouts=layouts, selected=settings["layout"])


def search_cards(page):
    for item in page["items"]:
        channel = item.pop("channel")
        item.update(local=item.pop("downloaded"), url=url_for("watch", v=item["id"]), channel=channel["name"],
                    channel_id=channel["id"], uploader_id=channel["handle"], avatar=channel["avatar"],
                    channel_is_verified=channel["verified"])
    return page["items"]


def local_page(query, offset):
    page = call("/search", params={"q": query, "offset": offset})
    return {"videos": search_cards(page), "more": page["pagination"]["more"]}


def results(query):
    settings = call("/me/search")
    remote = "download" in g.permissions
    return render_template("search.html", query=query, data=local_page(query, 0),
                           recommendation_settings=settings["settings"],
                           layout=settings["layout"] if remote else "local", sources=settings["sources"] if remote else {})


@search.get("/search/local")
def local():
    return local_page(request.args.get("q", ""), request.args["offset"])


@search.post("/search/<source>")
def remote(source):
    if source not in ("youtube", "nico"):
        abort(404)
    result = call("/search/" + source, method="POST", data={"q": request.form.get("q", "")}, allow=(502,))
    if result is None:
        return {"error": "Source search unavailable"}, 502
    return {"videos": search_cards(result)}

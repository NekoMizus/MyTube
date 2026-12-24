"""API discovery and interactive documentation."""

from flask import g, render_template, url_for

from .access import SCOPES
from .common import api

VERSION = "1.0.0"


@api.get("/v1/info")
def info():
    return {"server": "MyTube", "version": VERSION, "api_version": "v1", "providers": ["youtube", "nico"],
            "scopes": list(SCOPES), "openapi": url_for(".specification")}


@api.get("/v1/me")
def me():
    return {"id": g.user["id"], "username": g.user["username"], "scopes": sorted(g.scopes),
            "permissions": sorted(g.permissions & {"watch", "comments", "download"})}


@api.get("/docs")
def docs():
    return render_template("api-docs.html")


@api.get("/v1/openapi.json")
def specification():
    return document()


def obj(**fields):
    return {"type": "object", "properties": fields}


def array(items):
    return {"type": "array", "items": items}


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def choice(*values):
    return {"type": "string", "enum": list(values)}


string = {"type": "string"}
nullable = {"type": ["string", "null"]}
integer = {"type": "integer"}
number = {"type": "number"}
boolean = {"type": "boolean"}
provider = choice("youtube", "nico")
count = {"type": ["integer", "string", "null"]}
track = obj(url=string, lang=string, dub=boolean)
video = obj(id=string, provider=provider, title=string, downloaded=boolean, is_short=boolean,
            thumbnail=nullable, duration=number, view_count=integer, timestamp=number,
            upload_date=string, topic=string, entry_id=integer,
            channel=obj(id=nullable, name=nullable, handle=nullable, avatar=nullable))
channel = obj(id=string, name=string, handle=nullable, avatar=nullable, banner=nullable, description=nullable,
              layout=choice("tabs", "combined"), sources=array(ref("Channel")),
              channel_follower_count={"type": ["integer", "null"]}, channel_is_verified=boolean)
playlist = obj(id=string, title=string, description=nullable, creator=nullable, creator_id=nullable,
               source=choice("yt", "nv", "local"), view_count=count, revision=integer, total=integer,
               cover=nullable, editable=boolean, can_set_default=boolean, mine=string, shared=string)
kind = choice("video", "thumbnail", "metadata", "comments", "dub", "subtitles", "channel", "playlist")
schemas = {
    "Video": video,
    "Channel": channel,
    "Playlist": playlist,
    "Comment": obj(id=string, parent=nullable, author=string, text=string, timestamp=number,
                   avatar=string, like_count=integer, playback_time=number, author_is_uploader=boolean,
                   author_is_verified=boolean, is_favorited=boolean, is_pinned=boolean),
    "Playback": obj(id=string, downloaded=boolean, has_info=boolean, poster=nullable, previews=nullable,
                    expires_in=integer, tracks=array(track), audio=array(track),
                    sources=array(obj(url=string, height={"type": ["integer", "null"]}))),
    "Error": obj(code=string, message=string),
    "Job": obj(id=integer, kind=kind, state=choice("queued", "running", "done", "failed"), created=string,
               downloaded=boolean, has_info=boolean, video_id=string, channel=string, playlist_id=string,
               action=string, language=string, result=obj(), error=ref("Error")),
    "Download": obj(kind=kind, video_id=string, language=string, channel=string, playlist_id=string,
                    action=choice("add", "discover", "videos", "metadata", "shorts")),
    "PlaylistInput": obj(title=string, description=string, creator=string, creator_id=string,
                         view_count={"type": ["integer", "string"]}),
}
schemas["Download"]["required"] = ["kind"]
paging = {"limit": dict(integer, minimum=1, maximum=100, default=24),
          "offset": dict(integer, minimum=0, maximum=10000000, default=0)}
filters = {"provider": provider, "downloaded": boolean, "short": boolean}


def collection(item):
    return obj(items=array(item), pagination=obj(limit=integer, offset=integer, more=boolean))


def response(schema, description="Success"):
    result = {"description": description}
    if schema:
        result["content"] = {"application/json": {"schema": schema}}
    return result


def document():
    paths = {}

    def route(path, summary, output, *, method="get", query=None, scope="library:read",
              status=200, payload=None, example=None, note=""):
        params = [{"name": part[1:-1], "in": "path", "required": True,
                   "schema": integer if part in ("{job_id}", "{entry_id}") else
                   provider if part == "{provider}" else string}
                  for part in path.split("/") if part.startswith("{")]
        for name, schema in (query or {}).items():
            params.append({"in": "query", "name": name, "required": name == "q", "schema": schema})
        operation = {"summary": summary, "parameters": params, "description": note,
                     "security": [{"Bearer": []}] if scope else [], "x-scope": scope,
                     "responses": {str(status): response(output),
                                   "default": response(obj(error=ref("Error")), "Request failed")}}
        if payload:
            operation["requestBody"] = {"required": True, "content": {
                "application/json": {"schema": payload, "example": example}}}
        paths.setdefault(path, {})[method] = operation
        return operation["responses"]

    route("/info", "Discover server capabilities", obj(server=string, version=string, api_version=string,
          scopes=array(string), providers=array(provider), openapi=string), scope=None)
    route("/me", "Check your token", obj(id=integer, username=string, permissions=array(string), scopes=array(string)))
    route("/videos", "Browse videos", collection(ref("Video")), query=dict(paging, **filters, channel=string))
    base = "/videos/{video_id}"
    route(base, "Get a video", {"allOf": [ref("Video"), obj(description=string, like_count=integer,
          comment_count=integer, tags=array(string), height=integer, fps=number, language=string,
          chapters=array(obj(title=string, start_time=number, end_time={"type": ["number", "null"]})))]})
    route(base + "/playback", "Get playback URLs", ref("Playback"),
          note="Renew signed URLs by repeating this request. Durations and timestamps within a video use seconds.")
    route(base + "/comments", "Read downloaded comments", collection(ref("Comment")),
          query=paging, scope="comments:read")
    route(base + "/chat", "Read two minutes of chat", obj(start=integer, end=integer,
          items=array(obj(time=number, text=string))), query={"start": dict(integer, minimum=0)}, scope="comments:read")
    route(base + "/related", "Find related videos", collection(ref("Video")), query=paging)
    route(base + "/history", "Read metadata history", collection(obj(recorded=string, description=nullable,
          view_count=count, like_count=count, comment_count=count)), query=paging)
    route("/channels", "Browse channels", collection(ref("Channel")), query=paging)
    route("/channels/{channel_id}", "Get a channel and merged sources", ref("Channel"))
    route("/channels/{channel_id}/videos", "Browse channel uploads", collection(ref("Video")),
          query=dict(paging, **filters))
    route("/search", "Search locally", collection(ref("Video")), query=dict(paging, q=string))
    route("/search/{provider}", "Search YouTube or Nico", obj(items=array(ref("Video"))), method="post",
          scope="search:remote", payload=dict(obj(q=string), required=["q"]), example={"q": "nature"},
          note="Use youtube or nico. Returns up to 20 results.")
    route("/playlists", "Browse playlists", collection(ref("Playlist")), query=paging)
    base = "/playlists/{key}"
    route(base, "Get ordered playlist entries", {"allOf": [ref("Playlist"), collection(ref("Video"))]},
          query=dict(paging, order=choice("mine", "shared", "source")))
    write = "playlists:write"
    route("/playlists", "Create a shared local playlist", ref("Playlist"), method="post", scope=write,
          status=201, payload=dict(obj(**schemas["PlaylistInput"]["properties"], video_id=string), required=["title"]),
          example={"title": "Weekend"})
    route(base, "Edit a local playlist", None, method="patch", scope=write, status=204,
          payload=ref("PlaylistInput"), example={"title": "Weekend picks"})
    route(base, "Delete a local playlist", None, method="delete", scope=write, status=204)
    route(base + "/items", "Append a video", obj(entry_id=integer), method="post", status=201, scope=write,
          payload=dict(obj(video_id=string), required=["video_id"]), example={"video_id": "nv:sm9"})
    route(base + "/items/{entry_id}", "Remove one occurrence", None, method="delete", status=204, scope=write)
    route(base + "/order", "Save playlist order", None, method="put", status=204, scope=write,
          payload=dict(obj(scope=choice("mine", "shared"), revision=integer, entries=array(integer),
                           mode=choice("inherit", "source", "popular", "latest", "oldest", "custom")),
                       required=["scope", "mode", "revision"]),
          example={"revision": 0, "scope": "mine", "mode": "latest"},
          note="For custom order send every visible entry ID. Reload the playlist on 409.")
    replies = route("/downloads", "Queue a viewer download", obj(cached=boolean, result=obj()), method="post",
                    payload=ref("Download"), example={"kind": "video", "video_id": "nv:sm9"}, scope="downloads:write",
                    note="Video assets use video_id. Subtitles and dub also need language. Comments require comments:read. "
                         "Use channel for channel imports and playlist_id for playlists. Poll the returned URL on 202.")
    replies["202"] = response(obj(id=integer, url=string), "Queued or joined an active job")
    replies["202"]["headers"] = {"Location": {"schema": string}, "Retry-After": {"schema": integer}}
    route("/jobs", "Browse visible jobs", collection(ref("Job")), query=paging, scope="downloads:write")
    route("/jobs/{job_id}", "Check a job", ref("Job"), scope="downloads:write")
    for method in ("get", "head"):
        replies = route("/media/{video_id}/{asset}", "Read media" if method == "get" else "Inspect media",
                        None, method=method, note="Follow returned media links. A valid signed ticket also works without a bearer token.")
        if method == "get":
            replies["200"]["content"] = {"*/*": {"schema": {"type": "string", "format": "binary"}}}
            replies["206"] = dict(replies["200"], description="Byte range")
        operation = paths["/media/{video_id}/{asset}"][method]
        operation["security"].append({"MediaTicket": []})
        operation["parameters"].append({"name": "Range", "in": "header", "schema": string})
    return {"openapi": "3.1.0", "info": {"title": "MyTube API", "version": VERSION},
            "servers": [{"url": url_for(".info").removesuffix("/info")}], "paths": paths,
            "components": {"securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"},
                                               "MediaTicket": {"type": "apiKey", "in": "query", "name": "ticket"}},
                           "schemas": schemas}}

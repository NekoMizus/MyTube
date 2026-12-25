"""API discovery and interactive documentation."""

from flask import g, url_for

from ..accounts import PERMISSIONS, signup_mode
from ..auth import MAX_CSS_LENGTH, MAX_RECOVERY_DAYS
from ..download import LANGUAGE
from ..playlists import NV_LIST, YT_LIST
from ..sources import VIDEO_ID
from ..sync import BATCH_SIZE, HISTORIES, PREVIEW_FLAGS, PREVIEW_NUMBERS, PREVIEW_TEXT
from .access import SCOPES
from .common import DOWNLOAD_BATCH, SELECTION_LIMIT, api

VERSION = "1.5.0"


@api.get("/v1/info")
def info():
    return {"server": "MyTube", "version": VERSION, "api_version": "v1", "providers": ["youtube", "nico"],
            "signup": signup_mode(), "scopes": list(SCOPES), "openapi": url_for(".specification")}


@api.get("/v1/me")
def me():
    result = {"id": g.user["id"], "username": g.user["username"], "scopes": sorted(g.scopes),
              "permissions": sorted(g.permissions & {"watch", "comments", "download"})}
    if "session" in g.scopes:
        result.update(admin=g.admin, category=g.user["category"], category_id=g.user["category_id"],
                      sync_generation=g.user["sync_generation"],
                      permissions=sorted(g.permissions), css_enabled=bool(g.user["css_enabled"]),
                      has_css=bool(g.user["has_css"]), max_recovery_days=MAX_RECOVERY_DAYS,
                      permission_info={key: {"label": label, "description": desc}
                                       for key, (label, desc) in PERMISSIONS.items()})
    return result


@api.get("/v1/openapi.json")
def specification():
    return document()


def obj(**fields):
    return {"type": "object", "properties": fields}


def record(**fields):
    return dict(obj(**fields), required=list(fields))


def mapping(schema):
    return {"type": "object", "additionalProperties": schema}


def array(items):
    return {"type": "array", "items": items}


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def choice(*values):
    return {"type": "string", "enum": list(values)}


def variant(required, **fields):
    """A complete request alternative. Fields from other alternatives are invalid."""
    return dict(obj(**fields), required=required, additionalProperties=False)


string = {"type": "string"}
video_id = dict(string, pattern=f"^{VIDEO_ID.pattern}$")
selection = dict(array(video_id), minItems=1, maxItems=SELECTION_LIMIT)
language = dict(string, pattern=f"^{LANGUAGE.pattern}$", **{"not": {"pattern": "^[aA][lL][lL]$"}})
playlist_id = dict(string, pattern=f"^(?:yt{YT_LIST.pattern}|nv{NV_LIST.pattern})$")
nullable = {"type": ["string", "null"]}
integer = {"type": "integer"}
nullable_integer = {"type": ["integer", "null"]}
number = {"type": "number"}
boolean = {"type": "boolean"}
provider = choice("youtube", "nico")
search_layout = choice("tabbed", "side-by-side", "sequential")
windows = dict.fromkeys(("hourly", "daily", "weekly", "monthly"),
                        dict(nullable_integer, minimum=0, maximum=1000000000))
count = {"type": ["integer", "string", "null"]}
notification_summary = obj(user=integer, channels=array(string), unread=integer)
track = record(url=string, lang=string)
captions = record(url=string, lang=string, dub=boolean)
source = record(url=string, height=nullable_integer)
chapter = record(title=string, start_time=number, end_time={"type": ["number", "null"]})
video = obj(id=string, provider=provider, title=string, downloaded=boolean, is_short=boolean,
            thumbnail=nullable, preview_url=nullable, duration=number, view_count=integer, timestamp=number, unknown_channel=boolean,
            upload_date=string, topic=string, entry_id=integer,
            channel=record(id=nullable, name=nullable, handle=nullable, avatar=nullable, verified=boolean))
video["required"] = ["id", "title", "provider", "downloaded", "is_short", "channel", "thumbnail", "preview_url"]
channel = obj(id=string, name=string, handle=nullable, avatar=nullable, banner=nullable, description=nullable,
              layout=choice("tabs", "combined"), sources=array(ref("Channel")),
              channel_follower_count=nullable_integer, channel_is_verified=boolean)
channel["required"] = ["id", "name", "handle", "avatar"]
playlist = obj(id=string, title=string, description=nullable, creator=nullable, creator_id=nullable,
               source=choice("yt", "nv", "local"), view_count=count, revision=integer, total=integer,
               cover=nullable, editable=boolean, can_set_default=boolean, mine=string, shared=string)
playlist["required"] = ["id", "title", "source", "revision", "editable", "can_set_default"]
kind = choice("video", "thumbnail", "metadata", "comments", "dub", "subtitles", "channel", "playlist")
schemas = {
    "Video": video,
    "Channel": channel,
    "Playlist": playlist,
    "Comment": obj(id=string, parent=nullable, author=string, text=string, timestamp=number,
                   avatar=string, like_count=integer, playback_time=number, author_is_uploader=boolean,
                   author_is_verified=boolean, is_favorited=boolean, is_pinned=boolean),
    "Playback": record(id=string, downloaded=boolean, has_info=boolean, poster=nullable, previews=nullable,
                       preview_url=nullable, expires_in=integer, tracks=array(captions), audio=array(track),
                       sources=array(source)),
    "FeedSettings": obj(weights=mapping(number), rule_labels=mapping(string), tracking=mapping(string),
                        availability=string, infinite_scroll=boolean, personal=boolean, score_detail=string,
                        hover_previews=boolean, resume_previews=boolean, preview_delay_ms=integer, pending=boolean,
                        blocks=mapping(record(label=string, icon=string, mode=string)),
                        block_options=array(record(id=string, label=string, icon=string, description=string,
                                                   modes=mapping(string), mode=string, enabled=boolean, value=integer)),
                        rule_descriptions=mapping(string), lexicon=mapping(array(string))),
    "Error": record(code=string, message=string),
    "JobProgress": obj(stage=string, completed=integer, total=nullable_integer, downloaded_bytes=integer,
                       total_bytes=integer, total_bytes_estimate=integer, speed=integer, eta=integer),
    "JobResult": obj(playlists=integer, video_id=string, channel_id=string, id=string, missing=integer, shorts=integer,
                     processed=integer, inserted=integer, invalid=integer),
    "Job": obj(id=integer, kind=choice(*kind["enum"], "youniverse", "storage"),
               state=choice("queued", "running", "done", "failed"), created=string,
               dataset=choice("channels", "videos"), limit=integer,
               downloaded=boolean, has_info=boolean, video_id=string, channel=string, playlist_id=string,
               action=string, language=string, progress=ref("JobProgress"),
               result=ref("JobResult"), status=integer, error=ref("Error")),
    "Download": {"oneOf": [
        variant(["kind", "video_id"], kind=choice("video", "metadata", "thumbnail", "comments"), video_id=video_id),
        variant(["kind", "video_id", "language"], kind=choice("dub", "subtitles"), video_id=video_id, language=language),
        variant(["kind", "channel"], kind=choice("channel"), channel=dict(string, pattern=r"\S"),
                action=choice("add", "discover", "videos", "metadata", "shorts", "playlists")),
        variant(["kind", "playlist_id"], kind=choice("playlist"), playlist_id=playlist_id,
                action=choice("discover", "videos", "metadata")),
    ]},
    "PlaylistInput": dict(obj(title=string, description=string, creator=string, creator_id=string,
                              view_count={"type": ["integer", "string"]}), minProperties=1, additionalProperties=False),
}
# The same cards are used in feed, navigation, related and playlist snapshots.
schemas["Card"] = obj(
    id=string, title=string, url=string, local=boolean, unlabeled=boolean, thumbnail=nullable, channel=string,
    channel_id=nullable, uploader_id=nullable, avatar=nullable, duration=number, timestamp=number,
    channel_is_verified=boolean, unknown_channel=boolean, channel_follower_count=count,
    view_count=count, like_count=count, comment_count=count, is_short=boolean, tags=array(string),
    topic=string, playlists=array(string), next_ids=array(string), commenters=array(integer),
    entry_id=integer, list_position=integer, upload_date=string, description=string, language=string,
    height=integer, fps=number, poster=nullable, previews=nullable, chapters=array(chapter),
    versions=array(record(recorded=string, description=string)),
    growth=array(record(recorded=string, views=count, likes=count, comments=count)),
    signals=mapping({"oneOf": [number, array(number)]}),
)
schemas["Card"]["required"] = ["id", "title", "url", "local"]
schemas["Job"]["required"] = ["id", "kind", "state", "created"]
paging = {"limit": dict(integer, minimum=1, maximum=100, default=24),
          "offset": dict(integer, minimum=0, maximum=10000000, default=0)}
filters = {"provider": provider, "downloaded": boolean, "short": boolean}


def account_export():
    order = dict(mode=string, sequence=array(integer))
    exclusion = record(kind=choice("video", "channel"), target=string, label=string)
    request = obj(video_id=string, key=string, action=string, expected_id=nullable, url=string, language=string,
                  track_type=string, update=boolean, dataset=string, limit=integer)
    return record(
        exported_at=string,
        account=record(id=integer, username=string, admin=boolean, category_id=nullable_integer, category=nullable,
                       permissions=mapping(boolean), permission_overrides=mapping(boolean), download_limits=obj(**windows)),
        preferences=record(custom_css=string, search_layout=search_layout),
        sync=record(enabled=boolean, items=array(ref("SyncItem"))),
        channel_bells=array(record(channel_id=string, since=nullable_integer, seen=integer)),
        playlists=array(record(id=string, title=string, description=nullable, creator=nullable, creator_id=nullable,
                               view_count=count, metadata_updated=string, videos_updated=nullable, shared_order=record(**order),
                               items=array(record(entry_id=integer, video_id=string)))),
        playlist_orders=array(record(playlist_id=string, **order)),
        clips=array(record(id=string, name=string, video_id=string, start_ms=integer, end_ms=integer, created=string)),
        recommendations=record(
            preferences=mapping({"type": ["string", "boolean", "number"]}),
            exclusions=array(exclusion), locked_exclusions=array(exclusion), consent=mapping(string),
            rule_limits=array(record(rule=string, enabled=integer, minimum=number, maximum=number)),
            samples=array(record(rule=string, sample=string, video_id=string, value=integer, playlist_id=nullable))),
        downloads=array(record(id=integer, kind=string, created=string, state=string, status=nullable_integer,
                               requested_by_me=boolean, request=request)),
        activity=array(record(created=string, kind=string, action=string, status=nullable_integer)),
    )


schemas["AccountExport"] = account_export()


def sync_schemas():
    def item(kind, **fields):
        return variant(["kind", *fields], kind=choice(kind), **fields)

    def text(maximum):
        return dict(string, minLength=1, maxLength=maximum, pattern=r"\S", **{"not": {"pattern": r"\u0000"}})

    preview = variant(["title", "channel"],
                      **dict.fromkeys(PREVIEW_TEXT, text(1000)), **dict.fromkeys(PREVIEW_FLAGS, boolean),
                      **dict.fromkeys(PREVIEW_NUMBERS, dict(number, exclusiveMinimum=-(2**63), exclusiveMaximum=2**63)))
    targets = {"watch": dict(video_id=video_id), "search": dict(query=dict(text(200), pattern=r"^\S([\s\S]*\S)?$")),
               "subscription": dict(channel=text(512)), "saved": dict(video_id=video_id),
               "comment": dict(video_id=video_id, id=dict(string, pattern="^(?!root$)[a-zA-Z0-9_-]{1,128}$"))}
    records = [item("pause", history=choice(*HISTORIES), paused=boolean)]
    changes = [item("clear", history=choice(*HISTORIES))]
    for kind, fields in targets.items():
        changes.append(item(kind, **fields, remove={"const": True}))
        if kind == "comment":
            fields.update(text=text(10000), parent=text(512), timestamp=dict(number, minimum=0, exclusiveMaximum=10**12))
        record_schema = item(kind, **fields)
        record_schema["properties"]["remove"] = {"const": False}
        if kind == "saved":
            record_schema["properties"]["preview"] = preview
        records.append(record_schema)
    records.extend([item("progress", video_id=video_id, seconds=dict(number, exclusiveMinimum=0, exclusiveMaximum=10**9)),
                    item("rating", video_id=video_id, value={"enum": [-1, 1]})])
    changes.extend([item("progress", video_id=video_id, seconds={"const": 0}),
                    item("rating", video_id=video_id, value={"const": 0})])
    schemas["SyncItem"] = {"oneOf": records}
    schemas["SyncChange"] = {"oneOf": [ref("SyncItem"), *changes]}


sync_schemas()


def collection(item):
    return record(items=array(item), pagination=record(limit=integer, offset=integer, more=boolean))


def response(schema, description="Success"):
    result = {"description": description}
    if schema:
        result["content"] = {"application/json": {"schema": schema}}
    return result


def operation_id(path, method):
    # Deterministic names for generated clients, including both nested and top-level collections.
    parts = []
    for part in path.strip("/").split("/"):
        name = part.strip("{}").replace("-", "_").title().replace("_", "")
        parts.append("By" + name if part.startswith("{") else name)
    return method + "".join(parts)


def document():
    paths = {}
    ids = ("job_id", "entry_id", "token_id", "report_id", "request_id", "invite_id", "user_id", "category_id",
           "storage_id", "device_id")
    parameters = dict.fromkeys(ids, integer)
    parameters["provider"] = provider
    parameters["scope"] = choice("video", "channel", "playlist")

    def route(path, summary, output, *, method="get", query=None, scope="library:read",
              status=200, payload=None, example=None, note=""):
        params = [{"name": part[1:-1], "in": "path", "required": True,
                   "schema": parameters.get(part[1:-1], string)}
                  for part in path.split("/") if part.startswith("{")]
        for name, schema in (query or {}).items():
            params.append({"in": "query", "name": name, "required": name == "q", "schema": schema})
        if (method == "get" and path.startswith(("/videos", "/channels", "/home", "/navigation", "/watch/",
                                                 "/playlists", "/shorts", "/library/", "/search", "/clips",
                                                 "/notifications/inbox", "/admin/duplicates"))
                or path in ("/library/resolve", "/search/{provider}", "/notifications/read")):
            params.append({"name": "Prefer", "in": "header", "schema": choice("media=website"),
                           "description": "Sessions only. Use stable frontend media paths through a website proxy."})
        operation = {"operationId": operation_id(path, method), "tags": [path.split("/")[1]],
                     "summary": summary, "parameters": params, "description": note,
                     "security": [{"Bearer": []}] if scope else [], "x-scope": scope,
                     "responses": {str(status): response(output),
                                   "default": response(record(error=ref("Error")), "Request failed")}}
        if payload:
            if "properties" in payload:
                payload = dict(payload, additionalProperties=False)
            operation["requestBody"] = {"required": True, "content": {
                "application/json": {"schema": payload, "example": example}}}
        paths.setdefault(path, {})[method] = operation
        return operation["responses"]

    route("/info", "Discover server capabilities", record(server=string, version=string, api_version=string,
          scopes=array(string), providers=array(provider), openapi=string,
          signup=choice("setup", "invite", "approval", "closed", "open")), scope=None)
    identity_routes(route)
    sync_routes(route)
    view_routes(route)
    community_routes(route)
    recommendation_routes(route)
    admin_routes(route)
    lookup = record(requested_id=string, video={"oneOf": [ref("Video"), {"type": "null"}]})
    route("/library/resolve", "Resolve device-held video IDs in order", record(items=array(lookup)), method="post",
          payload=dict(obj(ids=dict(array(video_id), minItems=1, maxItems=100)), required=["ids"]),
          example={"ids": ["nv:sm9", "11111111111"]},
          note="Keeps duplicates, resolves merged videos and returns null for unavailable items. No history is saved.")
    route("/videos", "Browse videos", collection(ref("Video")), query=dict(paging, **filters, channel=string))
    base = "/videos/{video_id}"
    route(base, "Get a video", {"allOf": [ref("Video"), obj(description=string, like_count=integer,
          comment_count=integer, tags=array(string), height=integer, fps=number, language=string,
          chapters=array(chapter))]})
    route(base + "/playback", "Get playback URLs", ref("Playback"),
          note="Renew signed URLs by repeating this request. Durations and timestamps within a video use seconds.")
    route(base + "/comments", "Read downloaded comments", collection(ref("Comment")),
          query=paging, scope="comments:read")
    route(base + "/chat", "Read two minutes of chat", record(user=integer, start=integer, end=integer,
          items=array(record(time=number, text=string))), query={"start": dict(integer, minimum=0)}, scope="comments:read")
    route(base + "/related", "Find related videos", collection(ref("Video")), query=paging)
    route(base + "/history", "Read metadata history", collection(obj(recorded=string, description=nullable,
          view_count=count, like_count=count, comment_count=count)), query=paging)
    route("/channels", "Browse channels", collection(ref("Channel")), query=paging)
    route("/channels/{channel_id}", "Get a channel and merged sources", ref("Channel"))
    route("/channels/{channel_id}/videos", "Browse channel uploads", collection(ref("Video")),
          query=dict(paging, **filters))
    route("/channels/{channel_id}/playlists", "Browse a channel's playlist directory",
          collection(record(id=string, title=string, creator=nullable, total=nullable_integer, imported=boolean,
                            cover=nullable)), query=dict(paging, source=string))
    route("/search", "Search locally", collection(ref("Video")), query=dict(paging, q=string))
    route("/search/{provider}", "Search YouTube or Nico", obj(items=array(ref("Video"))), method="post",
          scope="search:remote", payload=dict(obj(q=string), required=["q"]), example={"q": "nature"},
          note="Use youtube or nico. Returns up to 20 results.")
    route("/playlists", "Browse playlists", collection(ref("Playlist")), query=paging)
    base = "/playlists/{key}"
    route(base, "Get ordered playlist entries", {"allOf": [ref("Playlist"), collection(ref("Video"))]},
          query=dict(paging, order=choice("mine", "shared", "source")))
    route(base + "/snapshot", "Load all visible playlist entries and playback orders",
          {"allOf": [ref("Playlist"), record(items=array(ref("Card")), creator_url=nullable,
                                            shared_order=array(integer), playback_order=array(integer),
                                            mine=string, shared=string)]}, scope="session",
          note="Items are in source order. Match the ordering arrays by entry_id, including repeated videos.")
    write = "playlists:write"
    route("/playlists", "Create a shared local playlist", ref("Playlist"), method="post", scope=write,
          status=201, payload=dict(obj(**schemas["PlaylistInput"]["properties"], video_id=string, video_ids=selection),
                                   required=["title"], **{"not": {"required": ["video_id", "video_ids"]}}),
          example={"title": "Weekend"})
    route(base, "Edit a local playlist", None, method="patch", scope=write, status=204,
          payload=ref("PlaylistInput"), example={"title": "Weekend picks"})
    route(base, "Delete a local playlist", None, method="delete", scope=write, status=204)
    route(base + "/items", "Append one or more videos in order",
          {"oneOf": [record(entry_id=integer), record(entry_ids=array(integer))]}, method="post", status=201, scope=write,
          payload={"oneOf": [variant(["video_id"], video_id=string), variant(["video_ids"], video_ids=selection)]},
          example={"video_id": "nv:sm9"})
    route(base + "/items/{entry_id}", "Remove one occurrence", None, method="delete", status=204, scope=write)
    route(base + "/order", "Save playlist order", None, method="put", status=204, scope=write,
          payload=dict(obj(scope=choice("mine", "shared"), revision=dict(integer, minimum=0),
                           entries=array(integer),
                           mode=choice("inherit", "source", "popular", "latest", "oldest", "custom")),
                       required=["scope", "mode", "revision"], allOf=[
                           {"if": {"properties": {"mode": choice("custom")}},
                            "then": {"required": ["entries"], "properties": {"entries": {"uniqueItems": True}}}},
                           {"if": {"properties": {"mode": choice("inherit")}},
                            "then": {"properties": {"scope": choice("mine")}}},
                       ]),
          example={"revision": 0, "scope": "mine", "mode": "latest"},
          note="Only personal orders can inherit. For custom order send every visible entry ID once. Reload on 409.")
    replies = route("/downloads", "Queue a viewer download", record(cached=boolean, result=ref("JobResult")), method="post",
                    payload=ref("Download"), example={"kind": "video", "video_id": "nv:sm9"}, scope="downloads:write",
                    note="Video assets use video_id. Subtitles and dub also need language. Comments require comments:read. "
                         "Use channel for channel imports and playlist_id for playlists. Poll the returned URL on 202.")
    replies["202"] = response(record(id=integer, url=string, joined=boolean), "Queued or joined an active job")
    replies["202"]["headers"] = {"Location": {"schema": string}, "Retry-After": {"schema": integer}}
    batch = obj(processed=integer, queued=integer, cached=integer, joined=integer, message=string, retry_after=integer)
    route("/downloads/batch", "Queue video downloads in order", dict(batch, required=["processed", "queued", "cached", "joined"]),
          method="post", scope="downloads:write",
          payload=dict(obj(video_ids=dict(selection, maxItems=DOWNLOAD_BATCH),
                           mode=choice("normal", "up_next", "background")), required=["video_ids"]),
          example={"video_ids": ["nv:sm9", "11111111111"]},
          note="Skip local media. Mode up_next keeps the first ID at normal priority and queues the rest in the "
               "background. Use background for subsequent batches. Resume at index processed after retry_after "
               "seconds. A message without retry_after indicates a configured limit.")
    route("/jobs", "Browse visible jobs", collection(ref("Job")), query=paging, scope="downloads:write")
    route("/jobs/availability", "Check availability of recent and active video downloads",
          obj(user=integer, videos={"type": "object", "additionalProperties": string}), scope="downloads:write")
    entry = obj(id=integer, kind=string, state=string, created=string, target=nullable, username=nullable,
                status=nullable_integer, language=nullable, action=nullable, title=nullable,
                error=nullable, progress=ref("JobProgress"))
    route("/queue", "Get up to 100 visible requests, active jobs first",
          record(items=array(entry), waiting=integer, user=integer), scope="session")
    route("/me/playlists", "List your own playlists by title", obj(playlists=array(obj(id=string, title=string))),
          scope="playlists:write")
    route("/jobs/{job_id}", "Check a job", ref("Job"), scope="downloads:write")
    for method in ("get", "head"):
        replies = route("/media/{video_id}/{asset}", "Read media" if method == "get" else "Inspect media",
                        None, method=method, note="Use the signed URL or a bearer token. For files, send a Range "
                        "and the previous ETag in If-Range to resume. A 200 response replaces the entire file.")
        headers = {"ETag": {"schema": string}, "Content-Length": {"schema": integer}}
        replies["200"]["headers"] = headers
        if method == "get":
            replies["200"]["content"] = {"*/*": {"schema": {"type": "string", "format": "binary"}}}
        else:
            replies["default"].pop("content")
        byte_range = {"Content-Range": {"schema": string}}
        replies["206"] = dict(replies["200"], description="Byte range", headers=headers | byte_range)
        replies["304"] = dict(response(None, "File unchanged"), headers={"ETag": headers["ETag"]})
        replies["416"] = dict(replies["default"], description="Unsatisfiable byte range", headers=byte_range)
        operation = paths["/media/{video_id}/{asset}"][method]
        operation["security"].append({"MediaTicket": []})
        for header in ("Range", "If-Range", "If-None-Match"):
            operation["parameters"].append({"name": header, "in": "header", "schema": string})
    return {"openapi": "3.1.0", "info": {"title": "MyTube API", "version": VERSION},
            "servers": [{"url": url_for(".info").removesuffix("/info")}], "paths": paths,
            "components": {"securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"},
                                               "MediaTicket": {"type": "apiKey", "in": "query", "name": "ticket"}},
                           "schemas": schemas}}


def identity_routes(route):
    creds = dict(obj(token=string, expires=string, restored=boolean), required=["expires", "restored"])
    password = {"type": "string", "format": "password"}
    device = dict(string, minLength=1, maxLength=80, description="Optional app or device label for this session.")
    route("/auth/login", "Sign in to a trusted client", creds, method="post", scope=None,
          payload=dict(obj(username=string, password=password, device=device), required=["username", "password"]),
          example={"username": "", "password": ""},
          note="Returns a full session token. Keep it private.")
    replies = route("/auth/signup", "Register or request an account", creds, method="post", scope=None, status=201,
                    payload=dict(obj(username=string, password=password, confirm=password, invite=string, device=device,
                                     mode=choice("setup", "open", "approval", "invite")),
                                 required=["username", "password", "confirm", "mode"]),
                    example={"mode": "open", "username": "", "password": "", "confirm": ""},
                    note="Use the signup mode in /info. Setup creates the only administrator.")
    replies["202"] = response(obj(pending=boolean), "Awaiting approval")
    route("/auth/logout", "End this session", None, method="post", scope="session", status=204)
    active = record(id=integer, kind=choice("app", "browser", "unknown"), name=nullable, created=nullable,
                    expires=string, current=boolean)
    route("/me/sessions", "List your active sign-ins", collection(active), query=paging, scope="session")
    route("/me/sessions/{device_id}", "Sign another device out", None, method="delete", scope="session", status=204,
          note="Use the ID from /me/sessions. For the current session use /auth/logout.")
    route("/me", "Check access", obj(id=integer, username=string, permissions=array(string), scopes=array(string),
          category=nullable, category_id=nullable_integer, admin=boolean, has_css=boolean, css_enabled=boolean,
          sync_generation=nullable,
          max_recovery_days=integer, permission_info=mapping(record(label=string, description=string))),
          scope="session or library:read")
    route("/me/password", "Change a member password and revoke existing credentials", None, method="put",
          scope="session", status=204, payload=dict(obj(current=password, password=password, confirm=password),
          required=["current", "password", "confirm"]), example={"current": "", "password": "", "confirm": ""})
    route("/me", "Delete a member account", obj(deadline=nullable), method="delete", scope="session",
          payload=dict(obj(current=password, days=dict(integer, minimum=0, maximum=365), confirm=choice("delete")),
                       required=["current", "days", "confirm"]), example={"current": "", "days": 30, "confirm": "delete"},
          note="Zero days deletes immediately. Sign in before the UTC deadline to cancel scheduled deletion.")
    route("/me/export", "Download your server data", ref("AccountExport"), scope="session")
    route("/me/appearance", "Read your stylesheet", obj(css=string, limit=integer), scope="session")
    route("/me/appearance", "Replace your stylesheet", None, method="put", status=204, scope="session",
          payload=dict(obj(css=dict(string, maxLength=MAX_CSS_LENGTH)), required=["css"]), example={"css": ""})
    layout = record(layout=search_layout)
    route("/me/search", "Get search layout", record(layout=search_layout, layouts=mapping(
          record(label=string, description=string)), sources=mapping(string), settings=ref("FeedSettings")), scope="session")
    route("/me/search", "Save search layout", None, method="put", status=204, scope="session",
          payload=layout, example={"layout": "tabbed"})
    app = obj(id=integer, name=string, scopes=array(string), created=string, expires=nullable, expired=boolean)
    tokens = collection(app)
    tokens["properties"]["available"] = array(string)
    tokens["properties"]["labels"] = mapping(string)
    route("/me/tokens", "List connected apps and available scopes", tokens, query=paging, scope="session")
    route("/me/tokens", "Issue an app token", obj(**app["properties"], token=string), method="post", status=201,
          scope="session", payload=dict(obj(name=string, scopes=array(choice(*SCOPES)),
          days=dict(integer, minimum=1, maximum=3650)), required=["name"]), example={"name": "TV", "days": 30})
    route("/me/tokens/{token_id}", "Revoke an app token", None, method="delete", scope="session", status=204)
    origins = dict(obj(origins=array(string)), required=["origins"])
    route("/admin/origins", "List allowed browser origins", origins, scope="admin session")
    route("/admin/origins", "Replace allowed browser origins", None, method="put", status=204, scope="admin session",
          payload=origins, example={"origins": ["http://127.0.0.1:8000"]})


def sync_routes(route):
    path = "/me/sync"
    generation = dict(string, pattern="^[0-9a-f]{32}$")
    example = "0123456789abcdef0123456789abcdef"
    replies = route(path, "Read private synced activity", record(user=integer, generation=nullable, revision=nullable,
                    items=array(ref("SyncItem")), next=nullable_integer), scope="session",
                    query=dict(after=dict(integer, minimum=0, maximum=2**63 - 1), since=generation),
                    note="Oldest first. Continue with after=next until null. Restart if revision changes. "
                         "Send since with the last revision on the first page to skip unchanged data.")
    replies["204"] = response(None, "Unchanged")
    route(path, "Enable sync for this account", record(user=integer, generation=generation), method="put",
          scope="session", payload=record(enabled={"const": True}), example={"enabled": True},
          note="Ask before enabling. Repeated calls preserve existing data.")
    route(path, "Apply private activity changes", record(revision=generation), method="patch", scope="session",
          payload=dict(obj(generation=generation, changes=dict(array(ref("SyncChange")), minItems=1, maxItems=BATCH_SIZE),
                           batch=dict(string, pattern="^[a-zA-Z0-9_-]{1,80}$"), merge=boolean),
                       required=["generation", "changes"],
                       **{"if": {"required": ["merge"], "properties": {"merge": {"const": True}}},
                          "then": {"properties": {"changes": array(ref("SyncItem"))}}}),
          example={"generation": example, "changes": [{"kind": "watch", "video_id": "nv:sm9"}]},
          note="Use the current generation. Send up to 512 KiB. Merge only missing items for initial imports. "
               "Reuse the batch ID for retries. The last 256 IDs are remembered. A 409 means stop syncing.")
    route(path, "Erase synced data and disable sync on all devices", None, method="delete", status=204,
          scope="session", payload=record(generation=generation), example={"generation": example})


def view_routes(route):
    cards = array(ref("Card"))
    creator = obj(channel_id=nullable, channel=string, uploader_id=nullable, avatar=nullable, listed=boolean)
    profiles = array(obj(**creator["properties"], banner=nullable, description=nullable,
                         layout=choice("tabs", "combined"), sources=array(creator), profile_loaded=boolean,
                         channel_follower_count=count, channel_is_verified=boolean))
    settings = ref("FeedSettings")
    route("/navigation", "Get sidebar creators, alerts, video aliases and the first local ID",
          record(channels=profiles, creators=array(creator), redirects=mapping(string), first=nullable,
                 notifications=notification_summary), scope="session", query=dict(refresh=boolean),
          note="Set refresh=false to use the current catalog without checking for new folders.")
    route("/library/choices", "List compact video choices for menus", record(videos=cards))
    route("/library/recommendations", "Get Home candidates and scoring inputs",
          record(videos=cards, user=integer, weights=mapping(number), rule_labels=mapping(string)), scope="session")
    route("/home", "Load a Home or channel snapshot", record(user=integer, videos=cards, channels=profiles,
          channel=string, source=nullable, filtered=boolean, settings=settings), scope="session",
          query=dict(feed=choice("history", "downloads", "subscriptions", "saved", "liked"), channel=string,
                     source=string), note="Rank Home on the device. For explicit feeds, apply the device's filters.")
    route("/shorts", "Get the Shorts feed", record(user=integer, videos=cards, selected=nullable, channels=profiles,
          settings=settings), scope="session", query=dict(v=string))
    playing = record(title=string, url=string, items=cards, index=integer)
    route("/watch/{video_id}", "Load the player and optional video details",
          obj(user=integer, video=ref("Card"), settings=settings, sources=array(source),
              tracks=array(captions), audio=array(track), comments=array(ref("Comment")), chat_url=string,
              channels=profiles, related=cards, alternates=cards, has_info=boolean,
              needs_download=boolean, needs_thumbnail=boolean, playlist={"oneOf": [playing, {"type": "null"}]},
              clip=record(name=string, start_ms=integer, end_ms=integer, url=string)),
          scope="session", query=dict(mode=choice("full", "short", "player"), clip=string, list=string, entry=integer),
          note="Full includes suggestions and playlist context. Short includes comments. Player returns media only.")
    route("/videos/{video_id}/stats", "Inspect local stream codecs", obj(size=integer, color=string,
          video=nullable, audio=nullable), query=dict(file=string, dub=string),
          note="Use the decoded media filenames without the query string. Omit file for the original.")
    route("/videos/{video_id}/sponsors", "Look up SponsorBlock skip ranges",
          obj(segments=array(obj(start=number, end=number, duration=number))),
          note="Optional external lookup for a downloaded YouTube video. Times are in seconds.")


def community_routes(route):
    clip = obj(id=string, video_id=string, name=string, start_ms=integer, end_ms=integer, url=string,
               title=string, thumbnail=nullable)
    route("/clips", "List your clips", collection(clip), query=paging, scope="session")
    fields = dict(video_id=string, name=string, start_ms=integer, end_ms=integer)
    route("/clips", "Save a clip", clip, method="post", status=201, scope="session",
          payload=dict(obj(**fields), required=list(fields)),
          example={"video_id": "nv:sm9", "name": "Opening", "start_ms": 0, "end_ms": 3000})
    route("/clips/{clip_id}", "Open a shared clip", clip)
    route("/clips/{clip_id}", "Delete your clip", None, method="delete", status=204, scope="session")
    summary = notification_summary
    inbox = obj(**summary["properties"], videos=array(obj(id=string, local=boolean, title=string,
                channel=nullable, thumbnail=nullable, timestamp=integer, url=string, unread=boolean)))
    route("/notifications", "Get enabled bells and unread count", summary, scope="session")
    route("/channels/{channel_id}/notifications", "Change upload notifications", summary, method="put",
          scope="session", payload=dict(obj(enabled=boolean), required=["enabled"]), example={"enabled": True})
    route("/notifications/inbox", "Preview the latest 50 alerts", inbox, scope="session")
    route("/notifications/read", "Open and acknowledge current alerts", inbox, method="post", scope="session")
    report = dict(kind=choice("video", "channel"), first_id=string, second_id=string)
    route("/duplicates", "Report two pages for review", obj(reported=boolean), method="post", scope="session",
          payload=dict(obj(**report), required=list(report)),
          example={"kind": "video", "first_id": "11111111111", "second_id": "nv:sm9"})
    compared = {"oneOf": [
        {"allOf": [ref("Card"), record(uploaded=nullable)]},
        record(id=string, name=string, handle=nullable, subscribers=nullable_integer, avatar=integer,
               total=integer, title=string, url=string, thumbnail=nullable),
    ]}
    route("/admin/duplicates", "Compare pending reports", collection(record(**report, id=integer, created=string,
          reporter=nullable_integer, username=nullable, pages=dict(array(compared), minItems=2, maxItems=2))),
          scope="admin session", query=paging)
    route("/admin/duplicates/{kind}/{report_id}", "Decide a duplicate report", obj(message=string),
          method="post", scope="admin session", note="Kind is video or channel. Include keep for any merge.",
          payload=dict(obj(decision=choice("dismiss", "merge", "tabs", "combined"), keep=string),
                       required=["decision"]), example={"decision": "dismiss"})


def recommendation_routes(route):
    session = "session"
    admin = "admin session"
    display = obj(advanced=boolean, score_detail=choice("low", "medium", "high"),
                  availability=choice("undownloaded", "downloaded", "both", "disabled"),
                  preview_delay_ms=dict(integer, minimum=0, maximum=60000, multipleOf=10),
                  hover_previews=boolean, resume_previews=boolean)
    setting = obj(label=string, description=string, default=number, minimum=number, maximum=number, step=number,
                  telemetry=boolean, modes=mapping(string), icon=string)
    groups = record(options=array(string), basic=array(string), blocks=array(string), telemetry=array(string))
    override = dict(obj(policy=choice("allow", "deny", "inherit"), minimum=number, maximum=number), required=["policy"])
    rule = obj(**setting["properties"], value=number, enabled=boolean, mode=string, points=number,
               revision=string, samples=integer, tracking=string)
    choices = record(score_detail=array(display["properties"]["score_detail"]),
                     availability=array(display["properties"]["availability"]), max_preview_delay_ms=integer)
    route("/me/recommendations", "Inspect personal settings, limits and consent",
          record(rules=mapping(rule), display=display, choices=choices, groups=groups), scope=session)
    route("/me/recommendations", "Update recommendations and Home blocks", None, scope=session,
          method="patch", status=204, payload=obj(display=display,
          rules=mapping(obj(value=number, mode=string, revision=string))),
          example={"rules": {"block_shorts": {"mode": "latest"}, "page_size": {"value": 24}}},
          note="Include the current revision for any telemetry change. Use mode use, record, keep, erase or off.")
    scope = {"scope": string}
    base = "/admin/recommendations"
    route(base, "Get policy for all, category:ID or user:ID", obj(scope=string, scopes=mapping(string), groups=groups,
          rules=mapping(obj(**setting["properties"], override=override))), scope=admin, query=scope)
    route(base, "Replace selected rule overrides", None, scope=admin, method="patch", status=204, query=scope,
          payload=dict(obj(rules=mapping(override)), required=["rules"]),
          example={"rules": {"page_size": {"policy": "allow", "minimum": 10, "maximum": 100}}})
    entry = obj(kind=choice("channel", "video"), label=string, target=string, visible=boolean)
    note = "Omit scope for personal exclusions. Only admins can specify a managed scope."
    route("/exclusions", "List personal and visible locked exclusions",
          obj(items=array(obj(**entry["properties"], id=integer, locked=boolean))), scope=session, query=scope, note=note)
    route("/exclusions", "Hide suggestions", None, method="post", scope=session, query=scope, status=204, note=note,
          payload=dict(entry, required=["kind", "target"]), example={"kind": "video", "target": "nv:sm9"})
    route("/exclusions/import", "Import up to 200 hidden video IDs", None, method="post", status=204,
          scope=session, payload=dict(obj(videos=dict(array(string), minItems=1, maxItems=200)), required=["videos"]),
          example={"videos": ["nv:sm9"]})
    route("/exclusions", "Clear your personal exclusions", None, scope=session, method="delete", status=204)
    route("/exclusions/{entry_id}", "Remove an exclusion", None, method="delete", scope=session,
          status=204, query=scope, note=note)
    route("/exclusions/{entry_id}/visibility", "Toggle whether members see a managed exclusion",
          None, method="post", scope=admin, status=204, query=scope)
    signal = dict(obj(revision=string, value={"type": ["integer", "null"]}), required=["revision", "value"])
    route("/telemetry", "Record an opted-in play sample", None, scope=session, method="post", status=204,
          payload=dict(obj(video=string, sample=string, playlist=string, signals=mapping(signal)),
                       required=["video", "sample", "signals"]),
          example={"video": "nv:sm9", "sample": "0123456789abcdef0123456789abcdef",
                   "signals": {"completion": {"revision": "from tracking", "value": 50}}})
    route("/telemetry/{rule}", "Clear a rule or all samples and invalidate prior revisions",
          None, scope=session, method="delete", status=204)


def admin_routes(route):
    from ..events import KINDS

    def admin(path, summary, output=None, **options):
        return route("/admin/" + path, summary, output, scope="admin session", **options)

    permissions = ("watch", "download", "comments", "custom_css")
    overrides = obj(**dict.fromkeys(permissions, choice("inherit", "allow", "deny")))
    user = obj(id=integer, username=string, admin=boolean, category_id=nullable_integer, category=nullable, overrides=overrides)
    policy = dict(obj(signup=choice("closed", "open", "invite", "approval"), default_category=integer),
                  required=["signup", "default_category"])
    admin("signups", "Get signup policy", obj(**policy["properties"], modes=mapping(obj(name=string, description=string, icon=string))))
    admin("signups", "Set signup policy", method="put", status=204, payload=policy,
          example={"signup": "invite", "default_category": 1})
    admin("invites", "List active invitations", collection(obj(id=integer, expires=string)), query=paging)
    admin("invites", "Create a single-use invitation", obj(id=integer, code=string, expires=string),
          method="post", status=201, note="Requires invite mode. Save the code now.")
    admin("invites/{invite_id}", "Revoke an invitation", method="delete", status=204)
    pending = collection(obj(id=integer, username=string, created=string))
    pending["properties"]["total"] = integer
    admin("requests", "List pending registrations", pending, query=paging)
    admin("requests/{request_id}", "Review a pending signup", method="post", status=204,
          payload=dict(obj(decision=choice("approve", "reject")), required=["decision"]), example={"decision": "approve"})
    admin("users", "List accounts", collection(user), query=paging)
    admin("users/{user_id}", "Inspect a member and overrides", user)
    member = dict(username=string, password=string, confirm=string, category_id=integer)
    admin("users", "Create a member account", user, method="post", status=201,
          payload=dict(obj(**member), required=list(member)),
          example={"username": "", "password": "", "confirm": "", "category_id": 1})
    admin("users/{user_id}", "Change category or selected overrides", method="patch", status=204,
          payload=obj(category_id=integer, overrides=overrides), example={"overrides": {"watch": "inherit"}})
    category = dict(obj(name=string, permissions=dict(obj(**dict.fromkeys(permissions, boolean)), required=list(permissions))),
                    required=["name", "permissions"])
    example = {"name": "Viewers", "permissions": {key: key == "watch" for key in permissions}}
    listing = collection(obj(**category["properties"], id=integer, members=integer))
    listing["properties"].update(custom_css=boolean, permissions=mapping(obj(label=string, description=string)))
    admin("categories", "List categories and site-wide CSS policy", listing, query=paging)
    admin("categories", "Create a category", obj(id=integer), method="post", status=201, payload=category, example=example)
    admin("categories/{category_id}", "Replace category permissions", method="put", status=204,
          payload=category, example=example)
    admin("categories/{category_id}", "Delete an unused category", method="delete", status=204)
    admin("custom-css", "Set site-wide custom CSS policy", method="put", status=204,
          payload=dict(obj(enabled=boolean), required=["enabled"]), example={"enabled": True})
    event = obj(id=integer, created=string, kind=string, user_id=nullable_integer, username=nullable, action=string,
                status=nullable_integer, detail=nullable)
    admin("logs", "Read activity events", obj(items=array(event), before=nullable_integer, kinds=mapping(string)),
          query=dict(kind=array(choice(*KINDS)), actor=integer, limit=dict(integer, minimum=1, maximum=100), before=integer),
          note="Repeat kind to select areas. Pass the returned before cursor for older records.")
    configuration_routes(admin)


def configuration_routes(admin):
    location = obj(id=integer, label=string, path=string, total=integer)
    admin("storage", "Read directories and storage rules",
          obj(locations=array(location), rules=mapping(integer), purposes=mapping(string)))
    admin("storage", "Add a writable directory on the server", obj(id=integer), method="post", status=201,
          payload=dict(obj(label=string, path=string), required=["label", "path"]),
          example={"label": "Archive", "path": "/mnt/archive/mytube"})
    admin("storage/{storage_id}", "Forget an unused directory", method="delete", status=204)
    rule = obj(id=dict(integer, minimum=0), purpose=choice("stage", "yt", "nv", "topic"), topic=string)
    admin("storage/rules", "Assign a storage location", method="put", status=204,
          payload=dict(rule, required=["id", "purpose"]), example={"id": 1, "purpose": "topic", "topic": "Nature"},
          note="Use ID 0 to clear a rule. Include topic only for the topic purpose.")
    assignment = "storage/{scope}/{target}"
    choices = record(total=integer, current=nullable_integer, locations=array(record(id=integer, label=string)))
    admin("storage/selection/options", "List storage labels for selected videos", choices, method="post",
          payload=record(video_ids=selection), example={"video_ids": ["nv:sm9"]})
    selected = admin("storage/selection", "Set storage for selected videos",
                     record(id=integer, url=string, joined=boolean), method="post", status=202,
                     payload=record(id=dict(integer, minimum=0), video_ids=selection),
                     example={"id": 1, "video_ids": ["nv:sm9"]})
    admin(assignment, "List storage labels for a video, channel or playlist", choices,
          note="Use a catalog ID. Current is null for mixed or unassigned videos and 0 for the default library.")
    replies = admin(assignment, "Set storage for all videos in the selection",
                    record(id=integer, url=string, joined=boolean), method="post", status=202,
                    payload=record(id=dict(integer, minimum=0)), example={"id": 1},
                    note="Use 0 for the default library. Poll the returned URL for the processed video count.")
    replies["202"]["headers"] = {"Location": {"schema": string}, "Retry-After": {"schema": integer}}
    selected["202"]["headers"] = replies["202"]["headers"]
    admin("queue", "Remove all waiting jobs for every account", record(removed=integer), method="delete",
          note="Running jobs continue. Completed and failed jobs stay in the history.")
    targets = choice("category", "user")
    listing = collection(obj(target=integer, name=string, **windows))
    listing["properties"].update(target=targets, windows=mapping(string))
    admin("limits", "Read rolling download limits", listing, query=dict(paging, target=targets))
    limits = dict(obj(category_id=integer, user_id=integer, **windows), required=list(windows),
                  oneOf=[{"required": ["category_id"]}, {"required": ["user_id"]}])
    admin("limits", "Replace all limits for one category or member", method="put", status=204,
          payload=limits, example={"category_id": 1, "hourly": 5, "daily": 25, "weekly": None, "monthly": None},
          note="Null leaves a window unlimited. Zero blocks new downloads.")
    provider = choice("yt-dlp", "youtube-js")
    dataset = choice("channels", "videos")
    admin("sources", "Get source preferences and available imports",
          obj(provider=provider, providers=mapping(string), datasets=array(dataset)))
    admin("sources", "Set the preferred metadata provider", method="put", status=204,
          payload=dict(obj(provider=provider), required=["provider"]), example={"provider": "yt-dlp"})
    option = obj(label=string, hint=string, default=string, minimum=integer, maximum=integer,
                 choices={"type": ["object", "null"], "additionalProperties": string})
    config = obj(label=string, description=string, parent=nullable, fields=mapping(option), extra=mapping(option),
                 values=mapping(string), inherited=mapping(string))
    admin("downloader", "Read downloader profiles, options and defaults", obj(configs=mapping(config), has_cookies=boolean))
    admin("downloader/cookies", "Replace the shared downloader cookie file", method="put", status=204,
          payload=record(contents=dict(string, writeOnly=True)), example={"contents": ""},
          note="Send a Netscape cookies.txt file up to 512 KiB. Applies to all users.")
    admin("downloader/cookies", "Remove the shared downloader cookie file", method="delete", status=204)
    admin("downloader/{config}", "Change downloader options", method="patch", status=204,
          payload=dict(mapping(nullable), minProperties=1), example={"socket_timeout": "45", "retries": None},
          note="Use a key from configs. Send values as strings or null to restore inheritance.")
    command = {"oneOf": [
        variant(["dataset", "limit"], dataset=dataset, limit=dict(integer, minimum=1, maximum=100000000), entire=boolean),
        variant(["dataset", "limit", "entire"], dataset=dataset, limit={"const": 0}, entire={"const": True}),
    ]}
    replies = admin("youniverse", "Queue a historical metadata import", obj(id=integer, url=string, joined=boolean),
                    method="post", status=202, payload=command,
                    example={"dataset": "channels", "limit": 1000},
                    note="A zero limit requires entire=true. Poll the returned URL with your admin session.")
    replies["202"]["headers"] = {"Location": {"schema": string}, "Retry-After": {"schema": integer}}

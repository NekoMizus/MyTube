# MyTube API v1

Build a client against the same library, providers and download queue as the
website. Start MyTube with the [setup guide](../README.md#setup). Existing
installations get two new SQLite tables for tokens and browser origins at
startup. No separate service or catalog copy is needed.

- [API explorer](http://127.0.0.1:5000/api/docs) sends real requests to your server.
- [OpenAPI 3.1](http://127.0.0.1:5000/api/v1/openapi.json) lists operations, parameters, bodies and responses.
- [Example web client](../examples/client/) demonstrates browsing, search, downloads and playback.

## Run the backend alone

After [setup](../README.md#setup), run `python -m flask --app app:create_api_app run`
instead of `python app.py` to serve just `/api/v1`. This uses the same database,
storage, background workers and OpenAPI document. HTML, static files, the
interactive explorer, cookie authentication and legacy routes are disabled.
Use one server mode at a time for your library.

The default server adds the website to this API. Initial pages and form
fallbacks use the same operations in process. Interactive controls and
settings use the JSON API. The website keeps its existing deep links.

## Sign in from a trusted frontend

Use `/api/v1` as the base URL. Send JSON objects with
`Content-Type: application/json`. Use HTTPS outside local development.

1. Read `GET /info` for the signup mode. If it is `setup`, the first
   successful signup creates the locked administrator. Do this locally.
2. Send `username` and `password` to `POST /auth/login`. To register, use
   `POST /auth/signup` with those fields, `confirm` and the current `mode`.
   Include `invite` for invite-only registration. A 202 means approval is
   pending. Closed signups return 403.
3. A successful login or signup returns a session `token` (`ms_…`),
   `expires` in UTC and `restored` if sign-in canceled a scheduled deletion.
   Store the token in the device's secure credential store. Send it as
   `Authorization: Bearer <token>` on subsequent requests.
4. Read `GET /me` for the current account, admin status, permissions and
   scopes. A session has full access to that account, including its
   administration features. End it with `POST /auth/logout`. Sessions
   expire after 30 days. Sign in again after a 401.

The built-in website sends its page's `X-CSRF-Token` header even on reads.
Only this explicit opt-in with a valid cookie lets login and signup set
an HttpOnly session cookie and omit the bearer token from the response.
Cookies alone never authenticate an API request. A bearer header takes
precedence on protected endpoints. External clients should omit cookies
and the CSRF header. All frontends share the
[password attempt limit](accounts.md#local-data).

### Account settings

These operations require a full session. See the explorer for JSON examples.

| Endpoint | Use |
|---|---|
| `GET /me/export` | Download the account's server records as JSON. |
| `GET` and `PUT /me/search` | Read or replace the search layout. |
| `GET` and `PUT /me/appearance` | Read or replace personal CSS when allowed. |
| `GET` and `POST /me/tokens` | List apps and available scopes or create an app token. Copy the secret immediately. |
| `DELETE /me/tokens/{token_id}` | Revoke one of your app tokens. |
| `GET` and `PUT /admin/origins` | As admin, read or replace the browser allowlist. |
| `PUT /me/password` | Send `current`, `password` and `confirm`. Sign in again after success. |
| `DELETE /me` | Send `current`, `confirm` set to `delete` and `days` from 1 to 365. Zero permanently deletes immediately. |

The last two operations are for members only. Both revoke existing
sessions and app tokens. The built-in website receives a fresh cookie
after a password change. See [account recovery](accounts.md#delete-your-account).

## Connect a scoped app

Sign in and open [Settings → API access](http://127.0.0.1:5000/settings/api).
Enter an app name, optionally set an expiration in days, choose permissions
and select **Create token**. Copy the token immediately. MyTube stores only
its digest. Use a separate token for each trusted app.

| Scope | What the app can do | Account permission |
|---|---|---|
| `library:read` (included) | Browse, search locally and play media | Watch videos |
| `comments:read` | Read downloaded comments and chat | View comments |
| `playlists:write` | Manage playlists and ordering | Watch videos |
| `search:remote` | Search YouTube and Nico | Add videos |
| `downloads:write` | Request downloads and view jobs | Add videos |

App tokens require **Watch videos**. Each request checks the current
[account permissions](accounts.md#set-permissions). Use `GET /me` to read
the account's video permissions and the token's effective `scopes`.
A token for an admin can edit other users' local playlists or see other
users' jobs when granted the relevant scope. Use a member account to limit
access. App tokens cannot manage credentials or administer the site.

Use **Revoke** to disconnect an app. Password changes and scheduling account
deletion revoke all tokens. Signing out of the website leaves apps connected.
Revocation blocks subsequent requests, including new byte ranges. Files
already received stay on the device.

Send `Authorization: Bearer <token>` on requests to your server. Keep tokens
out of URLs, shared code, browser storage and logs. Use HTTPS outside local
development. Configure any reverse proxy to omit authorization headers and
query strings from logs. Media links contain temporary credentials.

### First request

These examples use the default server. Change the host if needed. In Bash,
read your token without putting it in shell history.

```bash
read -rsp 'MyTube token: ' MYTUBE_TOKEN
export MYTUBE_TOKEN
echo
curl --fail-with-body -H "Authorization: Bearer $MYTUBE_TOKEN" \
  'http://127.0.0.1:5000/api/v1/videos?downloaded=true&limit=5'
```

An empty library returns an empty `items` array. The API base is
`/api/v1`. The explorer, specification and `GET /info` are public.
The sign-in and registration endpoints are public too.

This Python example uses the same environment variable and the project's
`requests` dependency.

```python
import os
import requests

api = "http://127.0.0.1:5000/api/v1"
headers = {"Authorization": "Bearer " + os.environ["MYTUBE_TOKEN"]}
response = requests.get(api + "/search", params={"q": "demo"}, headers=headers, timeout=15)
response.raise_for_status()
for item in response.json()["items"]:
    print(item["id"], item["title"], item["downloaded"])
```

### Run the standalone browser client

1. As admin, open **Settings → API access → Browser access for all users**.
   Add `http://127.0.0.1:8000` on its own line and save.
2. In another terminal at the project root, run
   `python -m http.server 8000 --bind 127.0.0.1 --directory examples/client`.
3. Open [the viewer](http://127.0.0.1:8000), enter the MyTube server URL and
   paste your token. Start with library access. Add remote search and
   downloads to try finding and playing a new video.
4. After playing a video, choose **Recent** to refresh the videos played
   in this tab. Reloading or disconnecting clears this list.

Cross-origin access starts disabled. Each entry must match the requesting
site's scheme, host and port exactly. Use HTTPS except for loopback HTTP
during development. Omit paths, trailing slashes and default ports.
The browser allowlist applies to the API only. Native apps and scripts
still authenticate with a token.

A browser client can fetch playback details and give a signed URL directly
to a video element.

```js
async function play(server, token, id, video) {
  const path = '/api/v1/videos/' + encodeURIComponent(id) + '/playback';
  const response = await fetch(new URL(path, server), {
    credentials: 'omit', redirect: 'error',
    headers: {Authorization: 'Bearer ' + token}
  });
  if (!response.ok) throw new Error((await response.json()).error.message);
  const media = await response.json();
  if (!media.sources.length) throw new Error('Download this video first.');
  video.crossOrigin = 'anonymous';
  video.src = new URL(media.sources[0].url, server);
  await video.play();
}
```

## Browse and play

- `GET /videos` returns catalog entries, downloaded first. Filter with
  `provider=youtube|nico`, `channel=ID`, `short=true|false` and
  `downloaded=true|false`. Users without **Add videos** see local entries.
  `GET /channels/{id}/videos` includes merged channel sources.
- Paginated lists accept `limit` (1–100, default 24) and `offset` (default 0).
  While `pagination.more` is true, advance the offset by the number of
  returned items. Repeated playlist entries each count once.
- `GET /search?q=...` includes matching local listings and suggestions
  visible to the account. Send `{"q":"demo"}` to `POST /search/youtube`
  or `POST /search/nico` for up to 20 remote results. Search terms are
  limited to 200 characters. A remote result may need a download before
  it has a catalog page.
- Use returned IDs unchanged, including the Nico prefix in `nv:sm9`.
  `GET /videos/{id}` resolves merged IDs to the kept page. Follow its
  `/comments`, `/chat?start=0`, `/history`, `/related` and `/playback`
  subpaths. Chat returns two minutes starting at the given second.
  History contains metadata snapshots. Watch history, likes, saved videos,
  progress, subscriptions and personal comments remain client-managed.
- For a page of device-held IDs, send `{"ids":["nv:sm9","11111111111"]}`
  to `POST /library/resolve`. Each of the 1–100 IDs produces an item with
  `requested_id` and a current `video` summary, in order, including repeats.
  Missing and inaccessible videos return `video: null`. The server does
  not save the list or queue downloads. Use `/home` and filter on the
  device if you prefer to keep every ID local.
- Playback returns `sources`, caption `tracks`, alternate `audio`, a poster
  and a `previews` image for seeking when available. Video summaries and
  playback also include `preview_url` for the lowest-resolution local
  stream. Times within media use seconds.
  Resolve relative links against the server. Never attach your token to
  external artwork URLs.
- Signed media links last up to an hour and work for one asset. Request
  playback again to renew them and resume at the previous position.
  Media files support `HEAD` and `Range` requests. API reads never queue
  missing downloads.

### Build a complete viewer

Use these snapshots with a session to reproduce the built-in views. They
return the complete candidate set for device-side ranking. Prefer the
paginated resources above for smaller requests. A snapshot card uses
`local` for download status, `channel` for the display name, `channel_id`
and `uploader_id` for channel identity. Its `url` is a website deep link.
In a native app navigate by ID and use the returned media URLs for playback.

- `GET /navigation` supplies sidebar channels, legacy creators, merged video
  ID redirects and the first local video. `GET /library/choices` lists compact
  menu entries and also works with a library token.
- `GET /home` returns videos, channel profiles, recommendation settings and
  scoring inputs. Use `channel` and optional `source` for a channel page.
  For history, downloads, subscriptions, saved or liked views, set `feed`
  to that name and apply the device's filters. `/library/recommendations`
  returns the candidates and weights for score comparisons.
- `GET /shorts?v=ID` selects a Short. Omit `v` to load the feed.
- `GET /watch/{video_id}` returns video details, sources, chapters, comments
  when permitted, alternate uploads, related cards and scoring settings.
  Pass `clip` or `list` and optional `entry` for playback context. Use
  `mode=short` for media and comments or `mode=player` for media alone.
  When `needs_download` is true, queue the video and refresh this snapshot.
- `GET /videos/{video_id}/stats` inspects the original file. Optionally pass
  `file` and `dub` filenames for other tracks. `/videos/{video_id}/sponsors`
  looks up SponsorBlock timings for a local YouTube video. Call it only
  when the viewer enables this external service.

## Queue downloads

Send a JSON object to `POST /downloads`. Choose one of these requests.

| Task | Example body |
|---|---|
| First watch | `{"kind":"video","video_id":"nv:sm9"}` |
| Update details | `{"kind":"metadata","video_id":"nv:sm9"}` |
| Thumbnail or comments | `{"kind":"thumbnail","video_id":"nv:sm9"}` or use `comments` |
| Subtitles or dub | `{"kind":"subtitles","video_id":"nv:sm9","language":"en"}` or use `dub` |
| Import a channel | `{"kind":"channel","channel":"@example","action":"add"}` |
| Import a playlist | `{"kind":"playlist","playlist_id":"ytPL123","action":"discover"}` |

Comments also require `comments:read`. Channel actions include `add`
(default), `discover` for profile details, and `shorts` for YouTube.
For playlists, prefix YouTube IDs with `yt` and Nico IDs with `nv`.
Playlist discovery is the default. Refresh an existing channel or playlist
using its stored ID and action `metadata` or `videos`.

A cached request returns 200 with `cached: true`. A new or joined job
returns 202 with `id`, `url`, `Location` and `Retry-After`. Poll that
URL with the same token, waiting the indicated seconds. The status request
returns 200 with `state` set to `queued`, `running`, `done` or `failed`.
Stop on either terminal state. Check `error.message` for failures. Video
jobs may report `downloaded: true` before previews finish. See
[queue limits](downloads.md#queue-and-limits).

`GET /jobs/availability` maps video IDs to their latest active or recent
download state for thumbnail badges. A full session can also read
`GET /queue` for the last 100 visible requests, including shared jobs.
The original requester's name is omitted for other members.

## Manage playlists

Create a shared list with `POST /playlists` and `{"title":"Weekend"}`.
Use `GET /me/playlists` for a title-sorted picker of your own lists.
Use the returned `id` as the playlist key. Append a library video by
posting `{"video_id":"nv:sm9"}` to `/playlists/{key}/items`.
Remove an occurrence with `DELETE /playlists/{key}/items/{entry_id}`.
Only local owners and the admin can edit local playlist contents.

`GET /playlists/{key}` returns entries in playback order. Use
`order=shared` or `order=source` to inspect other orders. To reorder,
send `PUT /playlists/{key}/order` with the current `revision`, a `scope`
of `mine` or `shared` and a `mode`. For `custom`, include all visible
entry IDs in an `entries` array in the desired order. On 409, reload
before editing again. See [playlist rules](playlists.md).

## Handle failures

Read `error.code` and `error.message` on HTTP errors. Check your input
on 400, reconnect on 401, check permissions on 403, and handle missing
resources on 404. Use JSON on 415. Respect `Retry-After` on 429. A 502
during search means the provider was unavailable. Clients should ignore
new response fields. Breaking contract changes will use a new API version.

## Browser integration test

With Playwright for Node and its Chromium executable installed, run
`PYTHONPATH=. python tests/api_browser.py` from the project root.
It starts the website, API-only backend and example client on loopback
with disposable data, generates a silent
test video with FFmpeg and simulates upstream search and downloads.

## Clips and channel alerts

With a session, list your clips at `GET /clips` or send a JSON object to
`POST /clips` with `video_id`, `name`, `start_ms` and `end_ms`. The video
must be local and the interval at least 100 milliseconds long. Share
the website `url` or the clip ID. Anyone with library access and the ID can
read `GET /clips/{clip_id}`. Only the owner can delete it with `DELETE` at
that path. Deletion invalidates the link and keeps the source video.

Read `GET /notifications` for enabled channels and unread count. Use
`PUT /channels/{channel_id}/notifications` with `{"enabled":true}` or
`false` to change the bell for that channel and its merged sources.
`GET /notifications/inbox` previews up to 50 uploads. Open the inbox with
`POST /notifications/read` to fetch and acknowledge the current alerts.

## Duplicate pages

Send `kind` (`video` or `channel`), `first_id` and `second_id` to
`POST /duplicates`. Repeated pairs return `reported: false`.
An admin can compare the pages via `GET /admin/duplicates` and post a
`decision` to `/admin/duplicates/{kind}/{report_id}`. Use `dismiss` to
leave both pages available. To merge, include the ID to `keep` and choose
`merge` for videos or `tabs` or `combined` for channels.

## Recommendation controls

A full session can use `GET /me/recommendations` to build the settings
screen. Each rule includes its label, range, step, effective value and
enabled state. Home blocks include available modes. Send only changed
fields with `PATCH /me/recommendations`. Invalid changes roll back together.

```json
{
  "display": {"availability": "both", "preview_delay_ms": 750},
  "rules": {"page_size": {"value": 40}, "block_shorts": {"value": 1, "mode": "latest"}}
}
```

Admins can read or patch `/admin/recommendations?scope=all`. Choose a
scope from the returned `scopes` map. Supply a `rules` object with
`policy` set to `allow`, `deny` or `inherit` per changed rule. Include
`minimum` and `maximum` to narrow the range. Each change replaces that
rule's override. See [how the settings combine](recommendations.md).

### Exclusions

Read `GET /exclusions`. Only unlocked rows can be removed with
`DELETE /exclusions/{entry_id}`. Post a `kind` of `video` or `channel`,
a `target` and an optional `label` to `/exclusions`. Import up to 200
video IDs in a `videos` array with `POST /exclusions/import`.
`DELETE /exclusions` restores all personal exclusions.

Admins can add `?scope=all`, `category:ID` or `user:ID` to manage that
scope, set `visible` on creation and use
`POST /exclusions/{entry_id}/visibility?scope=all` to toggle visibility.

### Optional telemetry

Never infer consent from an enabled rule. When a viewer changes a
telemetry rule, send its current `revision` with the change, even when
empty. Use `record`, `use`, `keep` or `erase` as described in
[recommendations](recommendations.md). A `pending` rule needs a new
decision. Fetch fresh settings before recording.

Only submit signals listed in the viewer's `settings.tracking` map.
Send `POST /telemetry` with `video`, a random UUID `sample` for the
play and a `signals` object. Each key maps to an object with `revision`
from tracking and an integer `value`. Reuse the sample ID to update
progress. On 403 stop sending and reload settings.

| Signals | Values |
|---|---|
| `completion`, `fatigue`, `emerging`, `audience` | Watched percentage from 0 to 100 |
| `time`, `weekday`, `season` | Local four-hour block 0–5, weekday 0–6 starting Sunday, or quarter 0–3 |
| `sentiment` | Score from −100 to 100, or null to remove the sample |
| Other signals | 1 when the event occurs. Include the top-level `playlist` ID for `playlist_frequency`. |

`DELETE /telemetry/{rule}` clears recorded data and rotates its revision.
Use `all` in place of a rule to clear every sample.

## Administer accounts

All `/admin` routes require a full administrator session. A scoped token
owned by the administrator cannot use them. List endpoints support
`limit` and `offset` unless noted.

| Endpoint | Use |
|---|---|
| `GET` and `PUT /admin/signups` | Read available modes or set both `signup` and `default_category`. |
| `GET` and `POST /admin/invites` | List active invitations or create one in invite mode. Only creation returns the code. |
| `DELETE /admin/invites/{invite_id}` | Revoke an invitation. |
| `GET /admin/requests` | List pending signup requests. |
| `POST /admin/requests/{request_id}` | Send a `decision` of `approve` or `reject`. Approval requires approval mode. |
| `GET` and `POST /admin/users` | List accounts or create one with `username`, `password`, `confirm` and `category_id`. |
| `GET` and `PATCH /admin/users/{user_id}` | Read a member or change their category and individual overrides. User 1 is locked. |
| `GET` and `POST /admin/categories` | Read the available permissions and categories or create a category. |
| `PUT` and `DELETE /admin/categories/{category_id}` | Replace a category or remove an unused one. |
| `PUT /admin/custom-css` | Send an `enabled` boolean to set the site-wide policy. |
| `GET /admin/logs` | Filter by `actor` ID and repeated `kind`. Pass the returned `before` cursor to load older events. |

Category writes take a `name` and a `permissions` object with a boolean
for each permission. Member changes can be partial. For example, this
request gives one member download access and restores the category
default for comments.

```json
{"overrides": {"download": "allow", "comments": "inherit"}}
```

Use `deny` to block a permission. See [accounts](accounts.md) for how
effective permissions change when a category or a site policy changes.

### Storage and download limits

Read `GET /admin/storage` for additional directories, purposes and
assignments. Add a `label` and absolute server `path` with
`POST /admin/storage`. The directory must already exist and be writable.
Use `PUT /admin/storage/rules` with its numeric `id` and a `purpose`
of `stage`, `yt`, `nv` or `topic`. For the last one, also send `topic`.
ID 0 clears a rule. Existing files stay in place.
`DELETE /admin/storage/{storage_id}` only forgets unused locations.

Use `GET /admin/limits?target=category` or `?target=user` to read rolling
download limits. The `target` on each item is its numeric ID. Replace
all four windows with `PUT /admin/limits` and exactly one of `category_id`
or `user_id`. Zero blocks new requests. Null leaves a window unlimited.
Category limits are shared by all members.

```json
{"category_id": 1, "hourly": 5, "daily": 25, "weekly": null, "monthly": null}
```

### Data sources and downloader

`GET /admin/sources` lists the available providers and datasets. Set
the preferred metadata reader with `PUT /admin/sources` and a `provider`
of `yt-dlp` or `youtube-js`.

Read `GET /admin/downloader` for each profile's regular and extra
options, descriptions, defaults and bounds. Resolve each option using
`values`, then `inherited`, then its `default`. Send only changed
options to `PATCH /admin/downloader/{config}` as strings. Null clears
an override. For example, to change the first watch timeout and reset
the video format, send this body to `/admin/downloader/watch`.

```json
{"socket_timeout": "45", "format": null}
```

To import [YouNiverse metadata](downloads.md#youniverse-batch-import), send `dataset`
(`channels` or `videos`) and an input row `limit` to
`POST /admin/youniverse`. Start with a small limit such as 1000.
Zero requests the entire file and requires `entire: true`. The full
import needs substantial disk space. Poll the returned job URL using
the admin session. Completed jobs return `processed`, `inserted` and
`invalid` counts in `result`.

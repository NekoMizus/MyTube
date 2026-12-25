# MyTube API v1

Build a client against the same library, providers and download queue as the
website. Follow the [quick setup](../README.md#setup) or
[run the services separately](deployment.md).

- The web client’s [API explorer](http://127.0.0.1:5000/api/docs) sends real requests to your server.
- [OpenAPI 3.1](http://127.0.0.1:5001/api/v1/openapi.json) lists operations, parameters, bodies and responses.
- [Recommendations, telemetry and admin endpoints](api-settings.md) cover personal and server settings.
- [Example web client](../examples/client/) demonstrates browsing, search, downloads and playback.

## Run the backend alone

Run `./start.sh --api-only` to serve `/api/v1` on port 5001.
Use the [API installation guide](deployment.md#api-only) for dependencies
and data paths. The optional website on port 5000 also forwards `/api/v1` requests
so existing clients can keep using that address.

### Where to make changes

| Code | Responsibility |
|---|---|
| [API server](../backend/app.py) | Start the library, accounts and workers. |
| [API routes](../backend/api/) | Authenticate requests, validate JSON, check scopes and call library code. |
| [Web client](https://github.com/NekoMizus/MyTube-client/blob/main/docs/deployment.md#development) | Render pages, handle browser sessions and forward API and media requests. |

Keep business rules in the backend. For example, both the login form and
a native app send credentials to `POST /auth/login`. Only the API runs
[the password checks](../backend/auth.py). Describe new operations in the
[schema](../backend/api/schema.py) and cover them with
[contract tests](#validate-the-contract) before wiring up a control.

## Sign in from a trusted frontend

Use `/api/v1` as the base URL. Send JSON objects with
`Content-Type: application/json`. Use HTTPS outside local development.

1. Read `GET /info` for the signup mode. If it is `setup`, the first
   successful signup creates the locked administrator. Do this locally.
2. Send `username` and `password` to `POST /auth/login`. To register, use
   `POST /auth/signup` with those fields, `confirm` and the current `mode`.
   Include `invite` for invite-only registration. A 202 means approval is
   pending. Closed signups return 403. Either endpoint accepts an optional
   `device` label of 1–80 printable characters, such as `Kitchen tablet`.
3. A successful login or signup returns a session `token` (`ms_…`),
   `expires` in UTC and `restored` if sign-in canceled a scheduled deletion.
   Store the token in the device's secure credential store. Send it as
   `Authorization: Bearer <token>` on subsequent requests.
4. Read `GET /me` for the current account, admin status, permissions and
   scopes. A session has full access to that account, including its
   administration features. End it with `POST /auth/logout`. Sessions
   expire after 30 days. Sign in again after a 401.

The API accepts bearer credentials and signed media links. The official
website stores the session token in its own signed HttpOnly cookie.
Its JavaScript sends the page's `X-CSRF-Token` header even on reads.
The website validates this header, sends the bearer token to the API
and removes session tokens from browser sign-in responses. Cookies alone
never authorize a JSON request. Explicit bearer credentials take precedence
on protected endpoints. External clients should omit cookies and the
CSRF header. All clients share the
[password attempt limit](accounts.md#local-data).

### Account settings

These operations require a full session. See the explorer for JSON examples.
With a session, `GET /me` also includes permission descriptions, the site
CSS switch, whether the account has a stylesheet and the account recovery
limit. `GET /me/search` supplies layout choices, provider names and feed
settings. `GET /me/tokens` includes display labels for scopes.

| Endpoint | Use |
|---|---|
| `GET /me/export` | Download the account's server records as JSON. |
| `GET /me/sessions` | List active sign-ins, current one first. Older sessions can have a null creation time. |
| `DELETE /me/sessions/{device_id}` | Sign out a different device using its public ID. For the current device use `POST /auth/logout`. |
| `GET` and `PUT /me/search` | Read or replace the search layout. |
| `GET`, `PUT`, `PATCH` and `DELETE /me/sync` | [Sync private activity](sync.md) between devices that opt in. |
| `GET` and `PUT /me/appearance` | Read or replace personal CSS when allowed. |
| `GET` and `POST /me/tokens` | List apps and available scopes or create an app token. Copy the secret immediately. |
| `DELETE /me/tokens/{token_id}` | Revoke one of your app tokens. |
| `GET` and `PUT /admin/origins` | As admin, read or replace the browser allowlist. |
| `PUT /me/password` | Send `current`, `password` and `confirm`. Sign in again after success. |
| `DELETE /me` | Send `current`, `confirm` set to `delete` and `days` from 1 to 365. Zero permanently deletes immediately. |

The last two operations are for members only. Both revoke existing
sessions and app tokens. See [account recovery](accounts.md#delete-your-account).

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
  'http://127.0.0.1:5001/api/v1/videos?downloaded=true&limit=5'
```

An empty library returns an empty `items` array. The API base is
`/api/v1`. The explorer, specification and `GET /info` are public.
The sign-in and registration endpoints are public too.

This Python example uses the same environment variable and the project's
`requests` dependency.

```python
import os
import requests

api = "http://127.0.0.1:5001/api/v1"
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

To test a first-party client, choose **MyTube account** in a trusted copy
of the viewer. It keeps the full session in memory and uses no cookies.
Select **Sign out** to revoke it. Closing the tab discards the token
locally. You can still revoke **Example web client** from
[Signed-in devices](accounts.md#signed-in-devices).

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
  visible to the account. Words can match across the title, creator and
  topic in any order. When an older title matches a downloaded video, the
  result uses the current library details and preview. Pagination extends
  through all matching YouNiverse listings, beyond Home’s 240-item sample.
  Send `{"q":"demo"}` to `POST /search/youtube`
  or `POST /search/nico` for up to 20 remote results. Search terms are
  limited to 200 characters. A remote result may need a download before
  it has a catalog page.
- Use returned IDs unchanged, including the Nico prefix in `nv:sm9`.
  `GET /videos/{id}` resolves merged IDs to the kept page. Follow its
  `/comments`, `/chat?start=0`, `/history`, `/related` and `/playback`
  subpaths. Chat returns two minutes starting at the given second.
  History contains metadata snapshots. For personal watch history, ratings,
  saved videos, progress, subscriptions and private comments, use local
  storage or the [opt-in sync API](sync.md).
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
  Media files support `HEAD` and `Range` requests. To resume, send a range
  such as `bytes=65536-` and set `If-Range` to the previous `ETag`. On 206
  check `Content-Range` before appending. On 200 replace the file. A 416
  means the range is out of bounds. To check for changes without fetching
  the same file again, send `If-None-Match` with its `ETag` and expect 304
  when unchanged. API reads never queue missing downloads.
- A website server using a full session can request `Prefer: media=website`.
  This replaces signed media links with stable frontend paths under
  `/media/` and `/thumbnails/`. The website must authenticate every request
  and stream it from the API's media endpoint. Other clients should use
  the default signed links.

### Build a complete viewer

Use these snapshots with a session to reproduce the built-in views. They
return the complete candidate set for device-side ranking. Prefer the
paginated resources above for smaller requests. A snapshot card uses
`local` for download status, `channel` for the display name, `channel_id`
and `uploader_id` for channel identity. Its `url` is a website deep link.
In a native app navigate by ID and use the returned media URLs for playback.

- `GET /navigation` supplies sidebar channels, legacy creators, notification
  counts, merged video ID redirects and the first local video. Use
  `?refresh=false` to read the index without looking for new folders.
  `GET /library/choices` lists compact
  menu entries and also works with a library token.
- `GET /home` returns videos, channel profiles, recommendation settings and
  scoring inputs. Use `settings.block_options` for the block editor, including
  disabled blocks. Use `channel` and optional `source` for a channel page.
  For history, downloads, subscriptions, saved or liked views, set `feed`
  to that name and filter with local or synced activity. For admin sessions,
  `GET /home?feed=downloads` includes `unlabeled` on local videos. It is
  true for files in the default library. `/library/recommendations` returns
  the candidates and weights for score comparisons.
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
| Find channel playlists | `{"kind":"channel","channel":"UCaaaaaaaaaaaaaaaaaaaaaa","action":"playlists"}` |
| Import a playlist | `{"kind":"playlist","playlist_id":"ytPL123","action":"discover"}` |

Comments also require `comments:read`. Channel actions include `add`
(default), `discover` for profile details, and `shorts` for YouTube.
For playlists, prefix YouTube IDs with `yt` and Nico IDs with `nv`.
Playlist discovery is the default. Refresh an existing channel or playlist
using its stored ID and action `metadata` or `videos`.

For an existing YouTube channel or Nico user, `playlists` refreshes the
directory without importing playlist contents. Read the saved cards with
`GET /channels/{channel_id}/playlists`. Use `source` to limit a merged
channel to one source ID. Each card includes an `id` for playlist discovery,
`imported`, a title and any available creator, cover and video count.
Viewers without download permission see only imported lists with local videos.

A cached request returns 200 with `cached: true`. A new or joined job
returns 202 with `id`, `url`, `joined`, `Location` and `Retry-After`. Poll that
URL with the same token, waiting the indicated seconds. The status request
returns 200 with `state` set to `queued`, `running`, `done` or `failed`.
Stop on either terminal state. Check `error.message` for failures. Video
jobs may report `downloaded: true` before previews finish.

Running jobs can include `progress.stage` and optional counts (`completed`,
`total`) or stream measurements (`downloaded_bytes`, `total_bytes` or
`total_bytes_estimate`, `speed` in bytes per second and `eta` in seconds).
Measurements apply to the current step and reset when the stream changes.
See [queue limits](downloads.md#queue-and-limits).

To queue up to 250 videos in order, send `{"video_ids":["nv:sm9","11111111111"]}`
to `POST /downloads/batch`. The response counts `queued`, `joined` and
`cached` videos. Their sum, `processed`, is the index of the first unprocessed
ID. If `retry_after` is present, wait that many seconds and send only the
remaining IDs. A `message` without `retry_after` means a configured limit
stopped the batch. Accepted jobs stay in the queue. Single and batch video
requests count a cache hit only when the original media file is present
and its metadata is available in the catalog.

The optional `mode` defaults to `normal`. For Watch recommendations, put
the next video first and use `up_next`. This gives the first ID normal
priority and queues the rest in the background. Use `background` for
later batches and retries once the first ID has been processed. If the
next video is already local, send only the remaining IDs in `background`
mode. A normal request promotes an existing background job.

`GET /jobs/availability` maps video IDs to their latest active or recent
download state for thumbnail badges. A full session can also read
`GET /queue` for up to 100 visible requests, including shared jobs.
Running jobs come first, then waiting jobs in queue order, then recent
results. The `waiting` count includes queued jobs beyond the first 100.
The original requester's name is omitted for other members.

With an admin session, send `DELETE /admin/queue` to remove all jobs in
the `queued` state across all accounts. The response includes a count,
such as `{"removed": 12}`. Polling a removed job returns 404.

## Manage playlists

Create a shared list with `POST /playlists` and `{"title":"Weekend"}`.
Use `GET /me/playlists` for a title-sorted picker of your own lists.
Use the returned `id` as the playlist key. Append a library video by
posting `{"video_id":"nv:sm9"}` to `/playlists/{key}/items`.
For several entries, supply `video_ids` instead of `video_id` on creation
or append. Send 1 to 10,000 IDs in order, including any repeats. The
append response returns `entry_ids` in that order. If one entry fails,
the whole playlist change rolls back.
Remove an occurrence with `DELETE /playlists/{key}/items/{entry_id}`.
Only local owners and the admin can edit local playlist contents.

`GET /playlists/{key}` returns entries in playback order. Use
`order=shared` or `order=source` to inspect other orders. To reorder,
send `PUT /playlists/{key}/order` with the current `revision`, a `scope`
of `mine` or `shared` and a `mode`. For `custom`, include all visible
entry IDs in an `entries` array in the desired order. On 409, reload
before editing again. See [playlist rules](https://github.com/NekoMizus/MyTube-client/blob/main/docs/playlists.md).

For a full editor, use a session to read `GET /playlists/{key}/snapshot`.
It returns all visible cards in source order, the revision and two arrays
of entry IDs, `shared_order` and `playback_order`. Each repeated video has
its own entry ID. Use `creator_url` for the optional channel link.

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

A channel merge combines synced subscriptions under the kept channel ID.
Old source IDs still work for sync changes. If a viewer had alerts on for
either channel, the bell covers all merged sources available to that viewer.
Each source keeps its own read history. To unsubscribe in a client, turn
off the bell and remove the subscription.

## Handle failures

Read `error.code` and `error.message` on HTTP errors. Check your input
on 400, reconnect on 401, check permissions on 403, and handle missing
resources on 404. Use JSON on 415. Respect `Retry-After` on 429. A 502
during search means the provider was unavailable. Clients should ignore
new response fields. Breaking contract changes will use a new API version.

## Test a client integration

Use the [manual API environment](deployment.md#api-only) from the project
root. Run `python -m unittest discover -s tests -v` for the API and launcher
tests. They use disposable data and run without the website.

The OpenAPI document gives each method and path a stable `operationId`
for code generation. The [explorer](http://127.0.0.1:5000/api/docs)
can filter by path, description or method. Use a disposable database
when testing writes.

### Validate the contract

The optional validator checks the specification, examples, successful
request bodies, JSON responses and errors. Every documented operation
must succeed on the standalone API.

```sh
python -m pip install openapi-spec-validator jsonschema
PYTHONPATH=. python tests/validate_api.py
```

### Test both repositories

Install the pinned client with `./start.sh --client` and stop it with Ctrl+C.
For development you can also clone MyTube-client directly into `client/`.
Run these commands in the backend environment. The last checks the API
contract before validating traffic from HTML pages, forms and older links.

```sh
python -m pip install -r client/requirements.txt
PYTHONPATH=.:tests:client python -m unittest discover -s tests/integration -v
PYTHONPATH=.:client python tests/validate_api.py --all
```

Run the [client tests](https://github.com/NekoMizus/MyTube-client/blob/main/docs/deployment.md#development)
in the client checkout. To release a new client version with MyTube, test
that revision in both suites, push it to MyTube-client, then record its
full commit ID in `client.version` and verify `./start.sh --client`.

### Browser integration test

With Playwright for Node and its Chromium executable installed, run
`PYTHONPATH=.:tests:client python tests/integration/api_browser.py`
from the project root. It starts the website, API and example client
on loopback with disposable data, generates a silent test video with
FFmpeg and simulates upstream search and downloads. It also checks private
sync across two browser contexts, interrupted writes, disconnect and erase.

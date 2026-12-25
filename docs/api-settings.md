# MyTube API settings and administration

[Sign in to API v1](api.md#sign-in-from-a-trusted-frontend) with a full
session. Prefix the following paths with `/api/v1`. See the
[API explorer](http://127.0.0.1:5000/api/docs) for examples.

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
rule's override. See [how the settings combine](https://github.com/NekoMizus/MyTube-client/blob/main/docs/recommendations.md).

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
[recommendations](https://github.com/NekoMizus/MyTube-client/blob/main/docs/recommendations.md). A `pending` rule needs a new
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

Use `GET /admin/storage/{scope}/{target}` with `video`, `channel` or
`playlist` and its ID to get labels, the distinct video count and the
current location ID. A null `current` means mixed or unassigned storage.
POST `{"id": 1}` to the same path to [set storage](downloads.md#set-storage-for-specific-videos).
ID 0 selects the default library. Poll the returned job URL for
`result.processed` or an error.

For selected videos, POST `{"video_ids":["nv:sm9","11111111111"]}` to
`/admin/storage/selection/options` to get the same choices. Include the
chosen `id` alongside `video_ids` and POST to `/admin/storage/selection`
to queue the move. Send 1 to 10,000 IDs. Repeats count once.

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

Read `GET /admin/downloader` for `has_cookies` and each profile's regular and extra
options, descriptions, defaults and bounds. Resolve each option using
`values`, then `inherited`, then its `default`. Send only changed
options to `PATCH /admin/downloader/{config}` as strings. Null clears
an override. For example, to change the first watch timeout and reset
the video format, send this body to `/admin/downloader/watch`.

```json
{"socket_timeout": "45", "format": null}
```

Use `PATCH /admin/downloader/queue` for [queue rate limits](downloads.md#queue-rate-limits).
For example, this sets a 30-second pause between jobs and a 1 MiB/s
transfer limit. Delays are in seconds and `limit_rate` is in KiB/s.

```json
{"job_delay": "30", "failure_delay": "180", "sleep_requests": "2", "thumbnail_delay": "1", "limit_rate": "1024"}
```

To add or replace [shared cookies](downloads.md#shared-cookies), send
`PUT /admin/downloader/cookies` with the UTF-8 file text in the JSON
string field `contents`. The API accepts Netscape files up to 512 KiB
and never returns their contents. Use `DELETE /admin/downloader/cookies`
to remove the file. Both operations return 204 on success.

To import [YouNiverse metadata](downloads.md#youniverse-batch-import), send `dataset`
(`channels` or `videos`) and an input row `limit` to
`POST /admin/youniverse`. Start with a small limit such as 1000.
Zero requests the entire file and requires `entire: true`. The full
import needs substantial disk space. Poll the returned job URL using
the admin session. Completed jobs return `processed`, `inserted` and
`invalid` counts in `result`.

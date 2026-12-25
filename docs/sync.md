# Private activity sync

Use `/api/v1/me/sync` with a [full account session](api.md). Ask before
connecting each device and separately before importing local data. Sync
starts off. Signing in, watching a video or listing search results does
not enable it. See [account controls](accounts.md#sync-across-devices).

**Watch videos** is required to enable, read or change sync. **View
comments** is also required to read or write private comments. The owner
can still export or erase the data after losing these permissions.

## Connect and read

1. Send `PUT` with `{"enabled":true}`. Save the returned `user` and
   `generation` for this server and account. Repeating this preserves the
   existing generation. A full session’s `GET /me` includes
   `sync_generation`, which is null while sync is off.
2. Read `GET /me/sync`. Each response contains `user`, `generation`,
   `revision`, `items` and `next`. Items come oldest first, up to 100
   per page. Send `?after=` with the returned `next` value until it is
   null. If the revision changes between pages, restart the read.
3. On the next refresh send `?since=` with the last complete revision.
   A `204` response means the snapshot is unchanged. On `200`, replace
   it with the new complete snapshot. A disabled account returns null
   generation and revision and an empty list.

Stop using the local sync state when the user or generation differs.
Treat both revision and generation as opaque strings.

## Write changes

Send a `PATCH` with the current generation and only the changes to apply.
This example records a play and a resume position together.

```json
{
  "generation": "0123456789abcdef0123456789abcdef",
  "batch": "phone-42",
  "changes": [
    {"kind": "watch", "video_id": "nv:sm9"},
    {"kind": "progress", "video_id": "nv:sm9", "seconds": 19.5}
  ]
}
```

| `kind` | Fields and behavior |
|---|---|
| `watch` | `video_id`. Replaying moves the entry to the front of history. |
| `search` | Trimmed `query`, up to 200 characters. Keeps the 100 most recent distinct searches. |
| `pause` | `history` is `watch` or `search`. Set `paused` to true or false. While paused, new entries for that history are ignored. |
| `clear` | `history` is `watch` or `search`. Clears that list and preserves pause settings and positions. |
| `progress` | `video_id` and `seconds`. Zero removes the position. |
| `rating` | `video_id` and `value`. Use 1 for like, -1 for dislike and 0 to remove. |
| `saved` | `video_id` for Watch later. Optional `preview` contains a title, channel and public card details. Links and credentials are excluded. |
| `subscription` | `channel` identifies the creator. Prefer a channel ID. Upload alerts are managed separately. |
| `comment` | `video_id`, client-generated `id`, `parent` (a comment ID or `root`), `text` and Unix `timestamp` in seconds. Reuse the ID to edit. |

For `watch`, `search`, `saved` and `subscription`, send the identifying
field and `"remove":true` to delete one item. To delete a private comment,
send `kind`, `video_id`, `id` and `"remove":true`. This also removes all
nested private replies on that video. Private comments never change
downloaded threads or upstream sites.

- Send 1–500 changes per request, up to 512 KiB. Changes apply in order
  and commit together. An invalid change rejects the whole batch. The
  latest accepted edit to each item wins.
- For an initial import, set `"merge":true` and send additions oldest
  first. Existing items keep their values. Clears and removals are invalid
  during import.
- An optional unique `batch` ID makes retries safe after a lost response.
  Reuse it only for the same request. The server remembers the last 256
  IDs per account. Success returns the current revision. Keep polling
  from the last snapshot you actually read so you see other devices’ edits.

## Disconnect or erase

To disconnect one device, stop sending changes and forget its local sync
state. To erase everything, confirm with the owner and send `DELETE` with
`{"generation":"0123456789abcdef0123456789abcdef"}` using the current
value. Success returns `204`. A stale write or erase returns `409`.
Discard pending changes from the old generation. Require fresh consent
before enabling sync again.

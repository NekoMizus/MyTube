# Downloads and playback files

## Library storage

MyTube stores the shared library in `instance/accounts.sqlite3`. This includes
channel profiles, listings, cached artwork, metadata history, chapters,
imported comments, related suggestions and playback filenames. Back up
the database, `src/videos/` and any [additional directories](#storage-directories)
together. Video, audio and subtitle files stay on disk.

Startup imports existing downloads and checks for changed files. Watch
downloads update the database automatically. After manually changing files in
`src/videos/` or `src/extras/`, restart MyTube or run this in the project
environment and reload the page.

```sh
python -m flask --app backend.app:create_api_app import-library
```

The importer reads changed JSON snapshots and keeps only the fields MyTube
uses. Pages read the database. Removing a JSON file keeps the imported
details. **Update comments** merges by ID, so incomplete results keep
earlier comments. If a drive goes offline, playback becomes unavailable.
Reconnecting it and rescanning preserves merged comments when the comments
file is unchanged. A manually changed comments file replaces the list.
To clear imported comments, put `[]` in that file and import again.

## Data sources

Under **Admin panel → Data sources**, choose yt-dlp (the default) or
YouTube.js for YouTube searches and video, channel and playlist metadata. The other
provider takes over if the first fails. An event records the fallback.
Only yt-dlp fetches playback files. Both metadata providers keep the
watch page’s related videos when available. You can also
[supply suggestions manually](https://github.com/NekoMizus/MyTube-client/blob/main/docs/browsing.md#where-the-feed-comes-from).
Nico uses yt-dlp for videos and Nico’s own pages and APIs for searches and creator data.

## Downloader settings

### Queue rate limits

Open **Admin panel → Downloader → Queue rate limits** and choose **Save
changes**. These settings apply to everyone, including admins, automatic
channel checks and **Download all**. The first job after an idle period
can start immediately.

| Setting | Default | What it controls |
| --- | --- | --- |
| Job delay | 15 seconds | Time from one job finishing to the next starting |
| Failure delay | 120 seconds | Minimum pause after a failed job |
| Request delay | 2 seconds | Metadata requests, starts of yt-dlp media transfers and YouNiverse range requests |
| Artwork delay | 1 second | Time between image requests when saving a listing, one image at a time |
| Speed limit | 2,048 KiB/s | Each yt-dlp video or audio transfer and each YouNiverse archive |

The [download queue](#queue-and-limits) shows the remaining wait. Each
queue keeps its own timing across restarts. Local storage moves skip the
delay. Zero removes the corresponding limit. Clear a field to restore its
default. Existing yt-dlp profile overrides still take priority. Allow
enough bandwidth for large videos to finish within the six-hour timeout
for speed-limited transfers.

When a downloader detects HTTP 429 or 503, it stops the job. The next job
waits for the longest of the job delay, failure delay and the source’s
`Retry-After` (up to 24 hours). Retry the failed item later. Other temporary
errors can trigger yt-dlp retries with increasing waits. Video and audio
default to three retries and one stream fragment at a time.

### Shared cookies

Open **Admin panel → Downloader → Cookies**. Choose a UTF-8 file in
Netscape cookies.txt format (up to 512 KiB), then select **Add file**.
You can replace or remove it here. Upload only cookies for YouTube or
Nico, over localhost or HTTPS. Everyone with download access can make
requests using the signed-in account, and downloads join the shared library.

You can also place the file at `~/.mytube/cookies.txt` in the home directory
of the account running the API. Keep it readable only by that account.
yt-dlp, YouTube.js and Nico use matching cookies for new requests.
MyTube leaves the file unchanged during downloads. Replace it
when the session expires. Without the file, requests continue anonymously.

### yt-dlp profiles

Open **Admin panel → Downloader** and choose a configuration. Adjust the
fields or choose **Add option** for controls such as request delay and
download speed. Choose **Save changes** to apply the settings to future
yt-dlp requests for everyone. Existing files stay in place.

- **Video** sets the preferred format and maximum resolution. The format
  can fall back to another format with sound. A resolution limit is strict,
  so a download can fail if no stream fits.
- **First watch** downloads a video and its details together. It inherits
  **Video** settings.
- **Channels** and **Shorts** each inherit **Playlists** settings. Choose
  **Shorts** to adjust yt-dlp for [Get Shorts](https://github.com/NekoMizus/MyTube-client/blob/main/docs/browsing.md#shorts) without
  changing full channel imports.
- Separate configurations control metadata, Nico thumbnails, YouTube
  and Nico comments, subtitles and dubbed audio. Each shows the options
  that apply to that task.

Clear a number or choose the default or inherited value to undo an override.
To clear every override in the selected configuration, choose **Restore
defaults**, then **Save changes**. MyTube stores overrides in SQLite.
Manual commands still use the files in `config/yt-dlp/`. These settings
do not change YouTube.js or YouNiverse imports.

## Watch downloads

Enter a YouTube ID or a Nico video ID such as `sm9`. You can also open
`/watch?nv=sm9` or use `nv:sm9` to distinguish an ambiguous 11-character
ID from YouTube. Nico downloads use the prefix `nv`.

Watch shows saved details or a listing immediately. On a first visit,
the title, description, thumbnail and related videos appear as they become
available. The player shows **Downloading video…** until the file is ready.
Playback controls appear without reloading the page, even while FFmpeg
builds seek previews (up to 720 frames). If the video download fails,
**Retry** reuses saved details. Missing thumbnails can be repaired separately.

With **Add videos**, starting playback queues the top recommendation if
it’s missing. Under **Settings → Recommendations**, set **Recommendations
to queue on Watch** to check the first 1–50 suggestions or enter 0 to turn
off automatic queuing. Loading more suggestions doesn’t queue them.
When enabled, the next playlist entry gets priority even if it falls
outside the selected recommendations.
Each new download uses storage and counts toward
your [download limits](#queue-and-limits). If the queue fills up, the page
retries while it stays open. Leaving stops further submissions and keeps
accepted jobs.

Expand the description, enter a language code such as `es` or `pt-BR`, and
choose **Get subtitles** or **Get dub**. Only tracks offered by the source
can be saved. Choose **Update comments** beside the comment count to fetch
comments. These actions require **Add videos** and comments also require
**View comments**. Reload after an update to see the changes.

**Update comments** saves Nico playback positions and requests chat replay
for past YouTube streams when available. Use it again for older Nico downloads
that lack timing. Chat appears only in [scrolling comments](https://github.com/NekoMizus/MyTube-client/blob/main/docs/browsing.md#player)
and stays separate from the discussion below the video. The player loads
two minutes of chat at a time, up to 64 messages per second.

## Manual YouTube downloads

To download individual parts manually, run the corresponding command from
the project root. The watch page uses `watch.conf` for a new video and
`video.conf` or `metadata.conf` for missing files. If only metadata is
missing, the video can play while MyTube fetches the details.

```sh
url='https://www.youtube.com/watch?v=DHqoavjUulU'
yt-dlp --config-locations config/yt-dlp/video.conf "$url"
yt-dlp --config-locations config/yt-dlp/metadata.conf "$url"
yt-dlp --config-locations config/yt-dlp/comments.conf "$url" > comments.json
```

Files go in `src/videos/yt<id>/` with the prefix `yt<id>`.

- **Video** saves one file with sound. It prefers WebM and falls back to the best available format.
- **Metadata** saves the info JSON and thumbnail. Expand the description on
  Watch and choose **Update metadata** to refresh them. Changed snapshots
  add a row to the view and like history. Use the dated buttons to browse
  earlier descriptions. Missing fields keep their previous values.
  Comments included in a snapshot join the saved comments by ID. Raw
  stream URLs stay out of SQLite.
- **Comments** prints one JSON array of comments and replies. Move the
  successful output to `src/videos/yt<id>/yt<id>.comments.json` before
  importing. Each reply’s `parent` is the ID of its parent comment.
  Set `playback_time` in seconds to place a message at a specific moment.
  The `timestamp` field records when someone posted it.
- **Chat replay** uses yt-dlp’s line-delimited `live_chat` JSON track.
  Save it as `src/videos/yt<id>/yt<id>.live_chat.json`. Importing `[]`
  in this file clears the saved replay.

## Add playback options

The original plays immediately in browsers that support its codecs. To make
a poster, seek previews and lower resolutions, run FFmpeg through the helper
after downloading the video and metadata.

```sh
python -m backend.prepare DHqoavjUulU
```

This skips existing outputs. Use `--heights 360 720` to select resolutions
or `--heights` alone to skip video encoding. Refresh the page when finished.
Auto quality uses the original local file. Stable volume uses the browser's
audio compressor. Choose WebVTT captions under **Subtitles/CC** and dubbed
audio under **Audio track**. The player detects these tracks and additional
resolutions by filename in the video folder.

| Example filename | Player option |
| --- | --- |
| `ytDHqoavjUulU.720p.webm` | 720p quality |
| `ytDHqoavjUulU.en.vtt` | English subtitles |
| `ytDHqoavjUulU.dub.es.m4a` | Spanish audio |
| `ytDHqoavjUulU.dub.es.vtt` | Spanish captions matching the dub |

Language codes and filenames above illustrate the convention. Only tracks
on disk are available. Use audio files synchronized to the full video.
The player prefers chapters from the info JSON. For videos without chapters,
add an array of `{"start_time": 0, "title": "Introduction"}` entries in
`src/extras/<id>/chapters.json`, ordered by start time in seconds.

## Storage directories

Use **Admin panel → Storage** to register a dedicated, writable directory.
Mount an external drive, network share or cloud filesystem on the host
first. Keep these paths private and outside public web folders. Register
each path once. MyTube indexes video folders in registered directories.

The working directory defaults to the MyTube project. Downloads use a
private staging folder there until the files are ready. Choose a final
directory by source, or override it for a topic. A pasted video ID
uses the topic in the metadata from its first download. The default
library is `src/videos/`. Changing a rule affects new folders only.
Keep the original directories mounted. To remove an unused directory,
first reset its assignments.
Removing a registration leaves files on disk.

### Set storage for specific videos

Admins can find videos in the default directory under **Downloads →
Unlabeled**. Open a video’s **⋯** menu and choose **Set storage**. On a
channel or playlist, use **Set storage** on the page itself for the whole
list or **Select videos** to pick a subset first. Pick a label
such as **Art** or **Default library**, then confirm.

The job moves each video’s entire folder for everyone. Videos without
files use the chosen location when downloaded, ahead of topic and source
rules. A channel includes all its merged sources and Shorts. Playlists
count repeated videos once. The job covers videos known when it starts.
Run it again to include later additions.

When merging duplicate videos, the kept page retains its files and storage
choice. If it has neither, it inherits the other page’s pending destination.
Merging leaves existing folders on disk.

Check **Settings → Download queue** for progress. Keep both drives mounted.
MyTube skips conflicting folders and keeps completed moves. Resolve any
conflicts before retrying.

## Queue and limits

Open **Settings → Download queue** to check your jobs and any shared
requests you joined. Admins see all jobs. The page refreshes every two seconds
while work is active. It shows running jobs first, then regular requests,
background recommendations and recent results. Up to 100 jobs appear at once.

Admins can choose **Clear queue** to remove all waiting jobs for every
account, including jobs beyond the first 100. Running jobs continue and
completed or failed jobs stay in the history. Cleared jobs no longer count
toward download limits.

Each running job shows its current step. For media transfers, the progress
bar tracks the current stream. Video and audio may download separately.
When available, the queue shows the size, speed and estimated time left.
An animated bar without a percentage means the total is unknown. A video
can be ready to watch while MyTube builds seek previews.

On a channel or playlist, **Download all** queues missing videos from the
saved list. **Select videos** lets you choose a subset. Leave the dialog
open until all requests are submitted. Each new video counts separately
toward your limits. See the [selection guide](https://github.com/NekoMizus/MyTube-client/blob/main/docs/browsing.md#download-or-organize-several-videos).

The browser submits a request once and checks its status in the background.
Closing a tab leaves the job running. The server uses submission order
within each priority. Opening a queued recommendation moves it to regular
priority. The server shares identical pending work, rechecks permissions and
reclaims interrupted jobs after two minutes without a worker heartbeat.

**Admin panel → Download limits** lets you set separate account and pooled
category limits over the last hour, day, 7 days or 30 days. Blank means
unlimited. Zero blocks requests. Limits count accepted jobs, including
failed attempts. Cache hits and joining an active job do not use another
slot. Members can have five outstanding jobs and submit ten per
minute. Admins bypass these limits. A channel refresh, playlist refresh,
**Get playlists** or **Get Shorts** job counts as one request. Importing
an individual playlist is a separate request.

## YouNiverse batch import

**Admin panel → Data sources → YouNiverse** streams historical channel
and video metadata from [Ribeiro and West’s dataset](https://zenodo.org/records/4650046).
Import channels first for names and subscriber counts. Choose an input
row limit for a sample. To stream an entire file, enter zero and check
the confirmation box. Check available disk space first. The video archive
is about 13.6 GB compressed and the expanded database and indexes are larger.

The importer has a separate queue so normal downloads can continue.
Limited imports request just the needed part of the archive when the
server accepts byte ranges. MyTube commits every 1,000 input rows.
Replaying an interrupted import skips existing IDs. Check **Activity logs**
for row counts. Batch listings never overwrite current metadata or fetch media.

For files already downloaded to the server, run these commands locally.
The importer also accepts uncompressed TSV and JSONL files. Omit
`--limit` to read a whole file.

```sh
python -m flask --app backend.app:create_api_app import-youniverse channels df_channels_en.tsv.gz
python -m flask --app backend.app:create_api_app import-youniverse videos yt_metadata_en.jsonl.gz --limit 10000
```

Home samples up to 240 listings from across the batch catalog per visit
for accounts with download access. Search by title, topic, creator or ID
to page through matches across the whole catalog. The sample size applies
only to browsing. SQLite builds a full-text index when FTS5 is available.

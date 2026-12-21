# MyTube

## Watch videos

Install FFmpeg and Deno for YouTube downloads. Run these commands from the
project root with Python 3.10 or newer.

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Enter an 11-character YouTube video ID on the [home page](http://127.0.0.1:5000/),
or open a watch link such as [the example at 4:04](http://127.0.0.1:5000/watch?v=DHqoavjUulU&t=244).
On the first visit, MyTube downloads the video and metadata, including a
thumbnail and English captions when available. The player opens when the
download finishes. Comments are never downloaded automatically.

Later visits reuse the files in `src/videos/yt<id>/`. If only metadata is
missing, the video can play while MyTube fetches the details. Open
[/watch](http://127.0.0.1:5000/watch) to play the first local video.
Keep the server local since visitors can trigger downloads to your disk.
Videos and generated files stay out of Git.

Press **?** to see the keyboard shortcuts. Click the elapsed time to show the
remaining time, or click the chapter name to browse chapters. Expand the
description to open the time-linked transcript.

Press **Shift + 0–9** to bookmark the current time. Press the same shortcut
again to jump back, or **Ctrl + Shift + 0–9** to delete that bookmark.
**Settings → Bookmarks** lets you add, visit and delete the ten bookmarks
for each video. Your browser saves them locally. Number keys on their own
still jump to a percentage of the video.

MyTube reads the saved metadata, captions and comment threads. Ratings,
subscriptions, Watch later, playback position and new comments are stored
in this browser. They do not change a YouTube account. Sharing copies a link
to this local server. Other downloads appear first in the queue. The example
also includes related videos that download when you open them in MyTube.
The control beside CC cycles through **Off → Autoplay → Loop video**. It starts off and
remembers your choice. Autoplay gives you five seconds to cancel before
opening the next video. Loop video repeats the current video.

## Manual downloads and optional comments

To download individual parts manually, run the corresponding command from
the project root. The watch page uses `watch.conf` for a new video, or just
`video.conf` or `metadata.conf` for missing files. The optional comments
command uses `mv`.

```sh
url='https://www.youtube.com/watch?v=DHqoavjUulU'
yt-dlp --config-locations config/yt-dlp/video.conf "$url"
yt-dlp --config-locations config/yt-dlp/metadata.conf "$url"
yt-dlp --config-locations config/yt-dlp/comments.conf "$url"
```

To use the local checkout with its virtual environment, replace `yt-dlp` in
these commands with `.ai/venv/bin/python .ai/yt-dlp/yt_dlp/__main__.py`.

Files go in `src/videos/yt<id>/` with the prefix `yt<id>`.

- **Video** saves one file with sound. It prefers WebM and falls back to the best available format.
- **Metadata** saves the info JSON, one thumbnail and English subtitles when available. It keeps existing files. For videos with dubbed audio, add `--sub-langs=-en,en-orig` to select the original English transcription if listed.
- **Comments** replaces `.comments.json` with one JSON array of comments and replies. Each reply's `parent` is the ID of its parent comment.

## Add playback options

The original plays immediately in browsers that support its codecs. To make
a poster, seek previews and lower resolutions, run FFmpeg through the helper
after downloading the video and metadata.

```sh
python -m src.prepare DHqoavjUulU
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

Run the Flask tests with `python -m unittest discover -s tests -v`.

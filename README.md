# MyTube

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-000000)
[![MIT license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

MyTube is a local video library and player. Browse downloads, search by
channel or topic, and save videos for later. MyTube uses yt-dlp to download
YouTube videos and their metadata when you open them.

## Setup

Install Python 3.10 or newer, FFmpeg and Deno. Run these commands from the
project root.

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open [Home](http://127.0.0.1:5000/) and enter an 11-character YouTube video
ID. Use **Create** to add another video. You can also open a watch link
such as [this example at 4:04](http://127.0.0.1:5000/watch?v=DHqoavjUulU&t=244).

The first visit downloads the video and metadata, including a thumbnail and
English captions when available. Comments are optional. Later visits reuse
the files in `src/videos/yt<id>/`. Open [/watch](http://127.0.0.1:5000/watch)
to play the first local video.

Keep the server local since visitors can trigger downloads to your disk.
Videos and generated files stay out of Git.

## Guides

- [Home feed, search, browser history and player controls](docs/browsing.md)
- [Manual downloads, optional comments and playback files](docs/downloads.md)

Run the Flask tests with `python -m unittest discover -s tests -v`.

# MyTube

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-000000)
[![MIT license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

MyTube is a local video library and player for YouTube and Nico. Browse
channels, make playlists and tune your recommendations. MyTube uses
yt-dlp to download a video when you open it. The built-in website and
other clients share a [versioned API](docs/api.md).

## Setup

Install Python 3.10 or newer, FFmpeg, Deno and Node.js 22 or newer. Run
these commands from the project root.

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
npm ci --ignore-scripts
python app.py
```

`python app.py` starts the website on port 5000 and the API on port 5001.
To start them separately, use `python -m backend.app` and
`python -m website.app` in separate terminals. The website can also use
a remote API. See [running the services separately](docs/deployment.md)
for smaller installs and upgrades.

Open [Home](http://127.0.0.1:5000/) locally and create the first account.
It is the only admin, and its credentials are locked. Save the password
somewhere safe. Signups start closed. Use **Admin panel** to grant access.

Enter a YouTube or Nico video ID on Home or choose **Create → Add a
channel** and paste a channel URL or @handle. You can also open a watch link
such as [this example at 4:04](http://127.0.0.1:5000/watch?v=DHqoavjUulU&t=244).

The first visit to a video downloads it and its metadata, including a thumbnail
when available. Captions and comments are optional. Later visits reuse
the files under `src/videos/` by default. Open [/watch](http://127.0.0.1:5000/watch)
to play the first local video.

Keep the development servers local. Accounts, videos and generated files
stay out of Git.

## Guides

- [Accounts, signup modes and permissions](docs/accounts.md)
- [Installation, service configuration and upgrades](docs/deployment.md)
- [API, app tokens and alternative clients](docs/api.md)
- [Channels, search, browser history and player controls](docs/browsing.md)
- [Playlists](docs/playlists.md)
- [Recommendations and exclusions](docs/recommendations.md)
- [Data sources, storage, download limits and playback files](docs/downloads.md)

Run the Flask tests with `python -m unittest discover -s tests -v` and the
JavaScript tests with `node --test tests/*.test.js`.

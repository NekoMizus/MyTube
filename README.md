# MyTube

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-000000)
[![MIT license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

MyTube is a self-hosted video library for YouTube and Nico. The backend
manages accounts, channels, playlists, downloads and playback through a
[versioned API](docs/api.md). Use the official [web client](https://github.com/NekoMizus/MyTube-client)
or connect your own.

![MyTube Home showing recent uploads, topic filters and watch progress in a sample library](docs/screenshots/home.webp)

<details>
<summary>More web client screenshots</summary>

![Video player with chapter markers and recommendations](docs/screenshots/watch.webp)

![Channel page with saved videos and videos available to download](docs/screenshots/channel.webp)

![A local playlist with controls for reordering videos](docs/screenshots/playlist.webp)

<img src="docs/screenshots/mobile.webp" width="360" alt="Mobile web player with a timestamped comment">

</details>

## Setup

Install Git, Python 3.10+ with venv and pip, Node.js 22+ with npm, FFmpeg
and Deno. In a POSIX shell, run these commands.

```sh
git clone https://github.com/NekoMizus/MyTube.git
cd MyTube
./start.sh
```

Accept the offer to download the web client, then open
[Home](http://127.0.0.1:5000/). Create the first account locally and save
the password somewhere safe. This account is the permanent admin and its
credentials are locked. Signups start closed.

Choose **No** or run `./start.sh --api-only` to start just the
[API](http://127.0.0.1:5001/api/v1/info). Use `./start.sh --client` to
install and run both services later. Press Ctrl+C to stop them.

After creating the admin account, use `./start.sh --lan` to connect the
[Android app](https://github.com/NekoMizus/MyTube-android/releases/latest)
or another device on a [trusted local network](docs/deployment.md#lan-access).
For upgrades and hosting, see [Running MyTube](docs/deployment.md).

## Guides

- [Accounts, signups and permissions](docs/accounts.md)
- [Providers, storage and download limits](docs/downloads.md)
- [API, app tokens and alternative clients](docs/api.md)
- [Browsing, playback and playlists](https://github.com/NekoMizus/MyTube-client#guides)
- [Backend and integration tests](docs/api.md#test-a-client-integration)

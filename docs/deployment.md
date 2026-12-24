# Running MyTube

Use the [quick setup](../README.md#setup) to run everything locally with
`python app.py`. It starts both Flask servers and stops them together on
Ctrl+C. The launcher always connects the website to the local API.

For separate processes, follow the steps below from the project root in
each terminal. You can use one checkout or put each service on a different
machine. Use the same MyTube release on both.

| Service | Default address | Owns |
|---|---|---|
| API | [127.0.0.1:5001/api/v1](http://127.0.0.1:5001/api/v1/info) | Accounts, SQLite, media files, providers and background jobs |
| Website | [127.0.0.1:5000](http://127.0.0.1:5000/) | HTML, static files, forms and the browser session cookie |

## API only

Install Python 3.10+, FFmpeg, Deno and Node.js 22+. Keep `backend/`,
`config/`, `package.json` and `package-lock.json` in the project root.
The API works without a website.

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r backend/requirements.txt
npm ci --ignore-scripts
python -m backend.app
```

Check [server info](http://127.0.0.1:5001/api/v1/info) and
[OpenAPI](http://127.0.0.1:5001/api/v1/openapi.json). Set up the first
account locally through [the API](api.md#sign-in-from-a-trusted-frontend)
or connect the website. The first account is the permanent admin.

Run one API process per library. It starts the download queues,
notification checks and database upgrades. Keep `instance/`, `src/videos/`,
`src/extras/` and any [additional storage](downloads.md#storage-directories)
on the API host. Paths entered in the admin panel refer to this host.
Run [library commands](downloads.md) here too.

## Website only

The website needs Python 3.10+ and the `website/` directory. A separate
installation needs no Node.js, download tools, database or media mount.

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r website/requirements.txt
python -m website.app
```

This connects to `http://127.0.0.1:5001`. To use another API, set the
address on the **website server** before starting it.

```sh
MYTUBE_API_URL=https://api.example.com python -m website.app
```

Use the origin or its `/api/v1` URL. Plain HTTP works on loopback.
The browser only needs access to the website. Pages, forms and media
use the same API as other clients. JavaScript calls `/api/v1` on the
website, which forwards requests to the configured API. This works
without adding the website to the browser origin allowlist.

The website creates a private signing key in `website/instance/website.key`
on first start. Keep it across restarts or supply a long random
`MYTUBE_WEB_SECRET` through the environment. Use the same secret for all
workers of one website. Changing it signs out that website's browsers.
Keep the website secret separate from the API's database and signing key.

## Upgrades and hosting

Stop the old server first. Back up [the library](downloads.md#library-storage)
and start the new API at the same project root. Existing accounts, app
tokens, playlists and downloads stay in place. Sign in to the website once
after upgrading. Keep the website origin unchanged to retain browser
history, likes and playback positions. Changing a password ends all
sessions and requires signing in again.

The commands above use local development servers. For hosting, serve the
WSGI factories `backend.app:create_api_app()` and `website.app:create_app()`
at their respective origins. Allow concurrent requests for streams and
controls. Use HTTPS and set `MYTUBE_SECURE_COOKIES=1` on the HTTPS website.
Forward range and conditional headers and allow long streaming responses.
Keep authorization headers, cookies and signed media queries out of logs.
Only expose a setup screen to people who should be able to claim the admin
account.

If the API is offline, the website can still serve static files and the
explorer. Account and library requests return 503. Check the API URL from
the website host. After an interrupted write, check the result before
submitting it again.

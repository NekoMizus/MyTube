# Running MyTube

## Local launcher

Install the [prerequisites](../README.md#setup) first. Run the launcher
from the MyTube repository. It checks for system tools, creates Python
environments under `.mytube/` and runs `npm ci --ignore-scripts` for
backend metadata providers. It reuses installed dependencies while their
manifests stay the same.

| Command | What starts |
|---|---|
| `./start.sh` | The API and an installed client. If the client is missing, choose whether to download it. |
| `./start.sh --client` | The API and the pinned client, downloading it if necessary. |
| `./start.sh --api-only` | Just the API. This skips all client checks and downloads. |

The API starts on [port 5001](http://127.0.0.1:5001/api/v1/info).
Once the API is ready, the launcher starts the selected website on
[port 5000](http://127.0.0.1:5000/). It connects the website to this local
API. Ctrl+C stops both processes. If one exits, the launcher stops the other.

[client.version](../client.version) records the tested commit from
[MyTube-client](https://github.com/NekoMizus/MyTube-client). The launcher
downloads it into the ignored `client/` directory. An unchanged installation
can restart offline. Updating MyTube can change the pin. The next client
start then needs access to GitHub and any new dependencies.

If a download fails, check connectivity and retry or start with
`--api-only`. If the launcher reports local edits, inspect them with
`git -C client status`. Save your work in a separate checkout before
updating the managed copy. Keep the website signing key private.

## LAN access

The launcher listens on this computer only by default. Create the first
admin account locally before enabling LAN access. Anyone who can reach
an unconfigured instance can claim that account.

Stop MyTube with Ctrl+C, then restart it with `./start.sh --lan`.
Use `./start.sh --lan --api-only` for the Android app alone or
`./start.sh --lan --client` to include the website.

On Linux, the launcher lists LAN addresses when the `ip` command is
available. Choose the address on the same network as your phone.
These examples use `192.168.1.20` as the computer’s Wi-Fi address.

- In MyTube for Android, enter `192.168.1.20` and leave **Port** blank
  to use port 5001.
- In a browser, open `http://192.168.1.20:5000/` for the website or
  `http://192.168.1.20:5001/api/v1/info` to check API access.

LAN mode listens on all IPv4 interfaces and uses unencrypted HTTP.
Use a trusted network and restrict incoming connections to that network
in your firewall. Keep these ports off the public internet. For remote
access, see [Upgrades and hosting](#upgrades-and-hosting).

### Diagnose intermittent stalls

Restart with `./start.sh --lan --diagnostics`. Add `--api-only` to skip
the website. The launcher prints a test link for each running service.
Anyone on the trusted LAN can use these checks without signing in.
Restart without `--diagnostics` to turn them off.

1. On the affected device, open `http://192.168.1.20:5001/diagnostics`
   in a browser, replacing the address with your server's LAN address.
   This checks the same API the Android app uses. Repeat on port 5000 to
   check the website and its connection to the API.
2. Keep the page visible. It requests server info every five seconds and
   shows the last 30 results. **Run 1 MB test** measures a fixed download
   directly from that port. The checks time out after 4 and 15 seconds,
   respectively.
3. Match a slow or failed check's eight-character ID to `id=` in the
   terminal. Both use UTC. **Total** measures the full request on the device.
   **Server** (`app_ms`) measures how long the service took to prepare
   headers. The page flags checks taking at least one second for server
   info or three seconds for the download.

The launcher independently checks `/api/v1/info` on localhost every five
seconds. You can also reproduce a stall in the app or website and compare
the terminal's `LAN` requests with nearby `localhost` checks.

| What you see | Where to look |
|---|---|
| Timeout with no matching `start` and healthy localhost checks | Device connection, Wi-Fi, routing or firewall |
| High `app_ms` or a `start` with no completion | Application work, storage or database delays |
| Low `app_ms` but high **Total**, especially for 1 MB | Network latency or available bandwidth |
| Slow server info only on port 5000 | Website gateway and its connection to the API |

Terminal `total_ms` and `bytes` measure the server's writes. Data can
still be in transit. `INTERRUPTED` can be normal when seeking or leaving
a video. Request timing lines omit addresses, URLs, credentials and
account details. Share only the relevant timing lines. The startup links
contain your LAN addresses.

## API only

For manual setup, install Python 3.10+, FFmpeg, Deno and Node.js 22+ with
npm. From the MyTube root, run these commands.

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
npm ci --ignore-scripts
python app.py
```

Both `python app.py` and `python -m backend.app` now start only the API.
Check [server info](http://127.0.0.1:5001/api/v1/info) and
[OpenAPI](http://127.0.0.1:5001/api/v1/openapi.json). Set up the first
account locally through [the API](api.md#sign-in-from-a-trusted-frontend)
or connect the website. Only expose setup to the intended administrator.

Run one API process per library. It starts the download queues,
notification checks and database upgrades. Keep `instance/`, `src/videos/`,
`src/extras/` and any [additional storage](downloads.md#storage-directories)
on the API host. Paths entered in the admin panel refer to this host.
Run [library commands](downloads.md) here too.

## Website only

Follow the [client setup](https://github.com/NekoMizus/MyTube-client#setup)
in a separate checkout to develop the website or run it on another host.
The client needs Python, Flask and Requests. To connect it to a remote
server, set `MYTUBE_API_URL` on the website host.

```sh
MYTUBE_API_URL=https://api.example.com python app.py
```

The browser only needs access to the website. Its gateway handles forms,
API requests and media. See [client settings](https://github.com/NekoMizus/MyTube-client/blob/main/docs/deployment.md)
for the signing key, secure cookies and troubleshooting.

## Upgrades and hosting

Stop the old server first. Back up [the library](downloads.md#library-storage)
and start the new API at the same project root. Existing accounts, app
tokens, playlists and downloads stay in place.

When upgrading from the combined repository, use `./start.sh --client`
to install the website. To preserve sessions, keep using the same
`MYTUBE_WEB_SECRET` if you set one. If you used the generated key, stop the
launcher before opening the website. Copy the old `website/instance/website.key`
over the newly generated `client/website/instance/website.key` with owner-only
permissions, then restart. Without the key, sign in again. Keep the website
origin unchanged to retain local activity and this browser’s
[sync choice](accounts.md#sync-across-devices).

The launcher uses development servers. For hosting, serve
`backend.app:create_api_app()` and `website.app:create_app()` from their
respective repositories. Use HTTPS and allow concurrent requests for streams
and controls. Forward range and conditional headers and allow long streaming
responses. Keep authorization headers, cookies and signed queries out of logs.

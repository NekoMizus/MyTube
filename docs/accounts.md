# Accounts and permissions

Create the first account locally before letting anyone else connect. It is
the only admin and always has full access. Its username, password and
permissions are locked. There is no admin password reset.

Choose your avatar → **Settings** to see your access. Members can change
their password here, which ends all sessions and revokes app tokens.
Sign in again with the new password. Usernames
are case-insensitive and passwords must be 12–128 characters long.

## Signed-in devices

Open **Settings → Account → Signed-in devices** to see active browser
and app sessions. Use **Sign out** next to a device to end just that
session. Device names come from the client. Older sign-ins may appear
as **Existing session** without a start time. To end the current session,
use the avatar menu. Manage [scoped app tokens](api.md#connect-a-scoped-app)
separately in **Settings → API access**.

## Download your data

Open **Settings → Account → Download JSON** to save `mytube-account.json`.
It includes your profile, permissions, preferences, playlists, notification
settings, recommendation data, download requests and activity log. Keep the
file private. It excludes credentials, sessions and media files.

Your browser adds its own saved data, including watch and search history,
replay counts, likes, subscriptions, Watch later, comments and playback
positions. These stay on your device during export. Download a copy in
each browser you use.
With JavaScript or browser storage disabled, the file contains only the
records saved on the server.

## Delete your account

Members can open **Settings → Account → Delete account**. Choose a recovery
period of 1–365 days (30 by default) or **Delete now**. Enter your current
password and check the confirmation box. Both options sign you out everywhere.
The locked admin account can’t be deleted.

For scheduled deletion, the sign-in page shows the deadline in UTC. Your
username stays reserved. Sign in before the deadline to cancel deletion and
restore access. Recovery ends at the deadline, even if MyTube is offline.
MyTube checks for expired accounts every minute while running and at startup.

Permanent deletion removes your account, local playlists, preferences,
notification settings and recommendation data. Shared videos stay in the
library. Activity logs and download records lose their link to your account.
Data saved in your browser and existing backups are unchanged.

## Manage signups

Choose **Admin panel → Signups** to save a signup mode and a default
category for new accounts. Changing the default leaves existing users in
their current category. You can always create an account directly under
**Users → Add user**.

| Mode | How someone joins |
| --- | --- |
| Open signups | Create an account and sign in immediately. |
| Closed signups | Submit a request. The account is created only when you approve it under **Users**. |
| Invite only | Enter a single-use code from the admin when signing up. |
| Closed | The admin creates every account. This is the initial setting. |

Pending requests reserve the username until approved or rejected. Switching
modes keeps pending requests, but approval requires **Closed signups**.

After saving **Invite only**, select **Create code** on the Signups page.
Copy the code before leaving the page and share it privately. Codes expire
after seven days, work only in invite-only mode and can be revoked by number.

## Set permissions

Under **Categories**, create or edit a set of permissions. Each member
belongs to one category. You can delete an empty category after choosing
another default.

| Permission | What it allows |
| --- | --- |
| Watch videos | Browse and play the shared library and create local playlists. Required for other video features. |
| Add videos | Search YouTube and Nico, download videos and tracks, import channels and playlists, and refresh metadata and listings. |
| View comments | Read downloaded comments and write comments and replies in this browser. |
| Custom CSS | Save and apply a personal stylesheet to the library. |

The initial **Members** category allows watching, comments and custom CSS. Users can
still save a copy of a playable video to their device without **Add videos**.

Use **Users → Edit** to change a member’s category or override individual
permissions. **Inherit** follows the category. **Allow** and **Deny** take
priority even after a category change. Changes apply on the next request.
Refresh an open page to update its controls.

Use [Download limits](downloads.md#queue-and-limits) to cap new requests and
[Feed policy](https://github.com/NekoMizus/MyTube-client/blob/main/docs/recommendations.md) to set recommendation rules. Both support
categories and individual members.

## Customize the appearance

Open **Settings → Appearance** and choose **Try example** or enter your
own CSS. The preview updates as you type. **Save changes** applies your
stylesheet to Home, Watch and playlists on every device where you sign in.
Refresh pages that are already open.

Only use CSS you trust. If a rule hides the controls, open
`/settings/appearance` directly. Settings always use the default theme.
Choose **Restore defaults** or clear the editor, then save.

Admins can disable **Custom CSS** for a category or override it for an
individual under **Users**. **Admin panel → Categories → Disable site-wide**
turns it off for everyone, including the admin and users with **Allow**.
Disabling access preserves saved styles. They apply again when access returns.

## Local data

MyTube creates `instance/accounts.sqlite3` automatically. Keep this file
private and include it in backups. It contains password hashes, signup
requests, invitations, permissions, sessions, the signing key and the
[shared library](downloads.md#library-storage). It also stores playlists,
personal stylesheets, recommendation settings, exclusions, optional telemetry and activity logs.
Deleting it loses these records and reopens first-account setup.
[History, likes and Watch later](https://github.com/NekoMizus/MyTube-client/blob/main/docs/browsing.md#home) stay on each device.

Sign out from the avatar menu to end a session. Sessions expire after
30 days at most. MyTube accepts up to 20 sign-in, signup, password change
and account deletion submissions combined per minute from one address.
The API sees the website server's address for requests from the website.

## Activity logs

**Admin panel → Activity logs** shows the latest 100 events in UTC. Filter
by account or check the areas you want to see. Use **Older events** to
continue with the same filters. MyTube records application startup, account
and admin actions, library API requests, download activity, denials and errors.
Logs omit request bodies, search terms, playback positions, file contents
and raw error messages. Keep the database private.

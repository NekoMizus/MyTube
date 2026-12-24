# Browsing and watching videos

## Home

Sign in and open [Home](http://127.0.0.1:5000/) to see downloaded videos.
With the [Add videos permission](accounts.md), you also see videos with
only metadata and related suggestions. Each video appears once. Opening a
suggestion starts the normal download on the watch page. **Downloads** lists
only videos with a local media file.

By default, a cloud with a down arrow in the top left of a thumbnail means
MyTube will download the video when you open it. A clock means queued, a
spinning ring means downloading and a red warning means the last attempt
failed. Open the video to retry. These states follow the active requests
and 100 most recent video requests visible in your [queue](downloads.md#queue-and-limits).

Under **Settings → Recommendations → Video availability indicators**, choose
**Undownloaded only** (default), **Downloaded only**, **Both** or **Disabled**.
Downloaded videos get a circled checkmark when enabled. Choose **Save preferences**
to apply your choice across devices.

[Infinite scroll](recommendations.md#infinite-scroll) loads the next page
automatically. Turn it off in **Settings → Recommendations** to use page
buttons instead.

Select **Customize** beside the topic filters to turn
[Home blocks](recommendations.md#home-blocks) on or off and choose which
videos each one shows. On phones, look for the sliders icon.

With library access, you can use the same sidebar on every page. On desktop,
**Menu** switches between full and compact views on Home, Watch and Playlists
and remembers your choice. On smaller screens, in theater mode, and in
Settings and the Admin panel, **Menu** opens the full sidebar over the page.
Press **Esc** or select the menu button again to close it.

Use **Create** (the **+** button on phones) to enter a YouTube or Nico
video ID. With an empty library, the same form appears on Home. Selecting a
file from your device in **Create** opens a temporary preview.

- Press **/** to [search](#search). Choose a local suggestion or press Enter
  to open the results page.
- Pick a topic above the grid, sort by upload date or views, or select
  **Unwatched**. Select a channel to see its videos.
- Open a video’s menu to share it, save it to **Watch later** or hide it
  with **Not interested**. Use **Restore hidden suggestions** below the grid to
  undo all dismissals.
- **History** lists recent plays. **Pause history** stops adding or reordering
  videos across tabs until you choose **Resume history**. **Clear history**
  removes the entire list for this account in this browser after confirmation.
  Both controls leave downloads, playback positions and
  [optional telemetry](recommendations.md#optional-telemetry) alone.

History, progress, ratings, subscriptions without alerts, saved videos
and new comments stay in this browser, separated by MyTube account. The
browser keeps a short preview for each saved remote video so **Watch later**
still works when Home shows a different sample. Removing it clears the preview.
The admin keeps the browser’s existing library preferences and history. Shared
links point to your local server and require sign-in.

## Duplicate videos

On a watch page, open **More actions → Report as duplicate**. Find the other
video by title, channel, link or ID, select it and choose **Send report**.
Both videos must already be in your library. Reporting leaves both pages
available while the admin reviews them.

In **Settings → Admin panel → Duplicates**, open either title to check the
video. **Leave separate** closes the report for that pair. To merge, select
**Keep this page** on one upload and choose **Merge videos**. If only one
video is downloaded, download the other first to keep it instead.

After a merge, old watch links, playlists, History and Watch later lead to
the kept page. You can search for either title. Switch source tabs below
the player to compare titles, channels, descriptions, tags and counts.
Playback and comments stay with the kept upload. Merging keeps both sets
of files on disk.

## Search

**Local** matches words in titles, channels, handles, topics and video IDs.
Downloads appear first. With **Add videos**, local results also include
metadata already in the library, such as channel listings, related videos
and YouNiverse imports. With infinite scroll off, choose **Show more local
results** to continue.

With **Add videos**, the selected source tab sends your query to YouTube or
Nico and shows up to 20 videos. You can switch tabs while a search is running.
Each tab keeps its results until you leave or reload the page. Submitting a
new query keeps the selected tab. Opening a video starts the usual watch
download if needed.

Use **Layout** on the results page or **Settings → Search** to choose a layout
for your account.

- **Side-by-side** puts Local on the left and the source tabs on the right.
  This is the default. Narrow screens stack the sections.
- **Sequential** puts Local above the source tabs. Use the arrow beside
  either heading to collapse or expand that section.
- **All tabbed** starts on Local. No query goes to a source until you select
  its tab.

### Search history

Focus the search box to repeat a recent search. MyTube saves the last 100
distinct searches you submit for this account in this browser. Repeating a
search moves it to the top. Typing or opening a results link adds nothing.

Open **Settings → Search → Search history** or choose **Manage search history**
in the suggestions. Select **×** beside one search to remove it, or choose
**Clear all** and confirm. **Pause history** keeps existing searches and
stops saving new ones across tabs until you choose **Resume history**.
These controls leave watch history and your browser’s own history unchanged.

## Channels

With **Add videos**, choose **Create → Add a channel** and enter a YouTube or Nico
channel URL, @handle or channel ID. MyTube saves the profile, avatar and
available listings and thumbnails for videos, Shorts and streams. Large
channels can take a few minutes. This skips media, subtitles and comments.

Opening a creator by ID or handle for the first time requests their profile
and images. Choose **Update video list** when you want to import the uploads.
Nico accepts user URLs such as `https://www.nicovideo.jp/user/419948` and
official channel URLs such as `https://ch.nicovideo.jp/ch2646036/video`.

Open a channel from the sidebar or select its name on Home or Watch.
On YouTube channels, switch between **Videos** and **[Shorts](#shorts)**.
Sort either list by **Latest**, **Popular** or **Oldest**. **Subscribe**
adds the channel to this browser’s Subscriptions feed.

On **Subscriptions**, select the channel pictures or **Manage** at the top
to see all your channels, including those without videos. Select a name to
open the channel or **Unsubscribe** to remove it from your feed and stop
its upload alerts.

- **Update metadata** refreshes the channel name, handle, description,
  subscriber count, verification, avatar and banner when available.
- **Update video list** checks all upload tabs, updates listings and retries
  missing thumbnails. It keeps your downloads even if an upload disappears.

The channel list uses information from YouTube’s listing pages. Dates and
view counts can be approximate. Opening a video starts the usual watch
download, including more detailed metadata. Accounts without **Add videos**
see only channels and videos with local media.

### Duplicate channels

On a channel page, choose **Report as duplicate**. Search your library by
channel name, handle, ID or link. Select the other channel and send the report.
Both channels need a saved profile with a channel ID.

In **Settings → Admin panel → Duplicates**, open either channel to compare
uploads. Choose **Leave separate** to dismiss the report. To merge, select
the page to keep and choose a layout.

- **Combine directly** mixes uploads in one sortable list. Each video shows
  its platform and original channel. Use **Update source** to choose which
  channel to refresh.
- **Combine with tabs** gives each original channel a separate tab. Sorting
  and refresh controls apply to the selected source. Old channel links open
  the matching tab.

Both layouts keep the chosen profile and one sidebar entry. Merging groups
applies the new layout to all their sources. Existing subscriptions follow
the merged page. Existing alerts stay on their original sources until you
change the bell, which controls all available sources together.

### Upload notifications

On a channel or watch page, select **Subscribe**, then the bell beside
**Subscribed**. A yellow bell means alerts are on for your account.
Select it again to mute the channel, or unsubscribe to stop both.

Open the bell in the header to see the latest 50 notifications and clear
the unread count. **View subscriptions** opens the full feed.

With **Add videos**, MyTube checks the channel’s video list every 24 hours
while the server is running. Overdue checks resume on startup. The first
current list sets the starting point. New listings found by automatic or
manual updates trigger alerts. Videos download only when opened.

Subscribers share a single [queued check](downloads.md#queue-and-limits).
It uses one eligible account’s download allowance. Without **Add videos**,
you can receive alerts for new uploads available locally, but your bell
cannot request a refresh.

## Where the feed comes from

Home reads the [SQLite library](downloads.md#library-storage). The first
category in a video’s metadata supplies its topic. An optional `channel.jpg`
in the video folder supplies a fallback channel picture.

To suggest videos alongside an existing video, put a JSON array in
`src/extras/<id>/related.json`. Each entry needs a video ID. This example
also supplies a title, channel and topic.

```json
[{"id": "Abc-d_12345", "title": "First steps", "channel": "Example", "topic": "Tutorials"}]
```

Optional fields include `duration` in seconds, `view_count`, `timestamp` in
Unix seconds and `uploader_id`. A cached `related-<suggested-id>.jpg` in
the original video folder supplies its thumbnail. Otherwise the browser
requests the thumbnail from YouTube. Home never runs yt-dlp.

## Shorts

Open **Shorts** in the sidebar or select a Short on Home. Subscriptions,
History, Watch later, Liked videos and Downloads offer **All**, **Videos**
and **Shorts** when the list includes Shorts.

With **Add videos**, choose **Get Shorts** on a channel’s **Shorts** tab
to save its Shorts listings and thumbnails. On the sidebar’s **Shorts**
page, the same button accepts a YouTube channel URL, @handle or channel ID.
It suggests the current creator when available. Choose **View Shorts** to
open the channel’s grid. The [queue](downloads.md#queue-and-limits) keeps
working if you close the page. **Get Shorts** keeps earlier listings.
Choose **Videos → Update video list** to check all uploads and remove
listings that disappeared from the channel.

To open one Short, paste its YouTube link into Search or Create. MyTube
uses the source’s Shorts labels and links when available. For older downloads, it also checks
for a **#shorts** title or a square or vertical video up to three minutes
long. These clues can miss Shorts or include other short videos.

Swipe, scroll or press **↑** and **↓** to change videos. The current Short
loops until you move on. **More actions → Turn on auto-scroll** advances
when it finishes. With download access, stopping on a remote Short starts
its download. Swiping away leaves a submitted download in the queue.

Tap to pause, double-tap to like, or drag the bottom bar to seek. Select
the title for the description. Use the side buttons to comment, share a
link or save to Watch later. **More actions** includes playlist saving,
speed, available subtitles and the sleep timer. Choose **Watch as video**
for the full player, including clips and A–B looping.

## Player

Press **?** to see the keyboard shortcuts. Click the elapsed time to show the
remaining time, or click the chapter name to browse chapters. Expand the
description to open the time-linked transcript.

Press **i** or select **Miniplayer** to keep watching in the corner while
you browse Home, search, playlists, clips or settings. Press **i** again
to expand, or close the miniplayer to stop playback. Opening another video
replaces the current one. **Automatic miniplayer** starts off. Turn it on
in the player settings or **Settings → Account → Playback** to minimize
when you follow a link in this tab.

In supported browsers, **Picture in picture** opens a floating video window
above other tabs and apps. Click the button again to bring it back.

Right-click the video or open **Settings → Stats for nerds** for live
playback details. The sCPN identifies this playback locally. Codec and color
details come from FFprobe. Connection speed uses completed media transfers
when available. Network activity covers the last update. **≈** marks an
estimate from the browser or buffer. **Mystery Text** shows playback state,
time, rate and the browser's media readiness and network codes.

To repeat part of a video, open **Settings → A–B loop**. Enter start and end
times or use the current position, then select **Loop section**. You can also
press **[** at the start and **]** at the end. Press `\` or click the
time range above the timeline to return to the regular playback mode.

Select **Clip** below a video to save a named segment. Start with the
current A–B loop or enter your own times, then choose **Preview** or
**Save clip**. Copy the link to share it with another signed-in viewer
with library access. The clip repeats until you choose **Watch full video**.
**Your clips** lists your saved segments. Deleting a clip disables its
link. Clips store timestamps and reuse the original media file.

**Settings → Sleep timer** starts off. Pick a preset or enter 1 to 1,440
minutes and select **Set**. The timer counts real time while the video plays
at any speed. Pausing, buffering and seeking stop the countdown. It continues
across videos in the same tab, including autoplay. When time runs out, the
player pauses and the timer turns off. Reopen **Sleep timer** to check the
time left, set a new duration or choose **Turn off**.

On YouTube videos, a small green tick on the seekbar marks the start of
each sponsor segment. Reveal the controls during a sponsor and select
**Skip sponsor** to jump to its end. Skipping is always manual.
If no timings match or the service is unavailable, playback continues
without the button.

**Settings → SponsorBlock** starts on. Turn it off to stop lookups for
your account in this browser. The MyTube server sends the first four
characters of the video ID’s SHA-256 hash to [SponsorBlock](https://sponsor.ajay.app/)
and caches results for up to an hour. SponsorBlock data is licensed under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).

Hover over or drag the seekbar to see how often you’ve played each part.
Taller peaks mark more plays. The preview shows the count and labels the
highest peaks **Most replayed**. MyTube counts a play when you watch past
the midpoint of a section. Skipping over it or previewing a thumbnail adds
nothing. Longer videos use wider sections.

Counts stay in this browser for your account. **Pause history** stops new
counts. Removing a video from History clears its counts, and **Clear history**
clears them for all videos.

Press **D** or use the **Scrolling comments** speech bubble to send comments
across the video from right to left. This starts off. Your browser remembers
the setting for your account. You need **View comments** to use it.

Nico comments and YouTube chat replays follow their original playback
positions. Other comments and replies, including your own, can use timestamps.
For example, `0:12 Opening 1:05 Guitar solo` shows “Opening” at 12 seconds
and “Guitar solo” at 1 minute 5 seconds. You can also use `1:02:03`.
The player skips messages when all rows are full and shortens long lines.
If nothing appears, [update comments](downloads.md#watch-downloads) and reload.

Press **Shift + 0–9** to bookmark the current time. Press the same shortcut
again to jump back, or **Ctrl + Shift + 0–9** to delete that bookmark.
**Settings → Bookmarks** lets you add, visit and delete the ten bookmarks
for each video. Your browser saves them locally. Number keys on their own
still jump to a percentage of the video.

Watch ranks [related suggestions](recommendations.md) from the current video.
Search and the library menus still include other downloads. Use **Shift + N**
for the next video and **Shift + P** for the previous one. In a playlist
these shortcuts follow your saved order.
Choose **Off**, **Autoplay** or **Loop video** directly beside CC. The player
remembers your choice separately for playlists. Autoplay gives you five seconds to cancel before
opening the next video. Loop video repeats the current video.

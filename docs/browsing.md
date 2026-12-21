# Browsing and watching videos

## Home

Sign in and open [Home](http://127.0.0.1:5000/) to see downloaded videos.
With the [Add videos permission](accounts.md), you also see videos with
only metadata and related suggestions. Each video appears once. Opening a
suggestion starts the normal download on the watch page. **Downloads** lists
only videos with a local media file.

Use **Create** (the **+** button on phones) to enter an 11-character YouTube
video ID. With an empty library, the same form appears on Home. Selecting a
file from your device in **Create** opens a temporary preview.

- Press **/** to search the library by title, channel, topic or ID. Choose a
  suggestion or press Enter for all matches.
- Pick a topic above the grid, sort by upload date or views, or select
  **Unwatched**. Select a channel to see its videos.
- Open a video’s menu to share it, save it to **Watch later** or hide it
  with **Not interested**. Use **Restore hidden videos** below the grid to
  undo all dismissals.
- **History** lists videos in the order you last played them. Removing one
  from history keeps its playback position and files.

History, progress, ratings, subscriptions, saved videos, hidden suggestions
and new comments stay in this browser, separated by MyTube account. The
admin keeps the browser’s existing library preferences and history. Shared
links point to your local server and require sign-in.

## Where the feed comes from

Home reads the [download folders](downloads.md) on each visit. It uses the
first category in a video’s metadata as its topic. An optional `channel.jpg`
in the video folder supplies the channel picture.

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

## Player

Press **?** to see the keyboard shortcuts. Click the elapsed time to show the
remaining time, or click the chapter name to browse chapters. Expand the
description to open the time-linked transcript.

Press **Shift + 0–9** to bookmark the current time. Press the same shortcut
again to jump back, or **Ctrl + Shift + 0–9** to delete that bookmark.
**Settings → Bookmarks** lets you add, visit and delete the ten bookmarks
for each video. Your browser saves them locally. Number keys on their own
still jump to a percentage of the video.

Other downloads appear first in the queue, followed by related suggestions.
The control beside CC cycles through **Off → Autoplay → Loop video**. It starts off and
remembers your choice. Autoplay gives you five seconds to cancel before
opening the next video. Loop video repeats the current video.

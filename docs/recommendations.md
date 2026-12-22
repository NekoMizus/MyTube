# Recommendations

Home suggests videos from the library. Watch only suggests entries from
the current video’s related list, including matching downloads. A playlist
queue follows its own saved order.

## Do not suggest

On a suggestion’s menu choose **Not interested** to hide a video, or
**Don’t recommend channel** to hide a creator. Under **Settings →
Recommendations**, remove an exclusion or add a video ID, channel ID,
handle or name. Prefix Nico video IDs with `nv:`. These choices follow
your account. Direct links, searches, library feeds and playlists still
work. **Restore hidden suggestions** on Home clears personal exclusions.

**Admin panel → Feed policy** applies exclusions to all members, a category
or an account. Each entry can be visible as a locked rule or hidden from
their settings. Members cannot remove either type. The first account
keeps full access.

## Points

Under **Recommendations**, use sliders or check **Advanced user** to
enter exact values. Set a rule to zero to skip it or give it negative
points to move matches down. Choose **Shuffle** for a random Home feed.
Topic filters keep that order. Explicit sorts such as **Most viewed**
take priority. **Feed policy** lets the admin disable a rule or limit
its range. Account, category and site limits all apply. If their ranges
do not overlap, that rule is off.

By default Home uses the 20 most recent plays and counts each liked
video twice. Both settings can be set to zero. History, likes,
subscriptions and playback positions stay in this browser. The ranking
uses the videos available in the feed as references and skips matching
a video to itself. Watch uses the current video as its only reference.

- A full match earns the assigned points. For comparisons with multiple
  videos, the score is a weighted average. Shared title words, tags
  (including topics) and commenters use the fraction of distinct values
  in common. Commenters use temporary numbers for authors among the first
  200 downloaded comments, only if you can read comments.
- Similar duration uses the shorter length divided by the longer one.
  New experience favors unfamiliar channels, titles and tags. Next on
  playlists follows your effective playlist order.
- Popularity counts use a logarithmic scale. Recency falls to half after
  30 days. Views per day counts the first day as one full day. Missing
  counts earn no points. Ties keep the original order.

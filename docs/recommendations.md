# Recommendations

Home suggests videos from the library based on your preferences.
Watch ranks the current video’s related list together with library videos
that share a creator, title word, tag, topic, playlist or commenter.
This works even when the video has no saved related list. Watch shows
50 matches at a time.

Watch compares each suggestion with the current video. It can use public
counts such as total likes. Your watch history, likes, subscriptions,
playback positions and telemetry only affect Home scores. **Next** and
autoplay use the top suggestion unless a playlist supplies the queue.

## Home blocks

On Home, select **Customize** beside the topics, change a switch or
recommendation option, then select **Save changes**. The same choices
appear under **Settings → Recommendations → Home blocks**. All five
blocks start on. Your choices follow your account.

| Block | How it picks videos |
| --- | --- |
| Shorts | Show recommended, newest, most viewed or unwatched Shorts. Turning this off hides Shorts on Home. The [Shorts page](browsing.md#shorts) stays available. |
| Music | Match a music topic or tag. Choose most or least listened, recommended or newest. |
| Watch again | Start with the videos you watched most recently, longest ago or most often. |
| Discover new creators | Pick one video per channel outside your history and subscriptions. Choose recommendations, smaller channels, fewer views or newer uploads. |
| From your subscriptions | Show the newest uploads, unwatched videos or recommendations from channels you follow. |

**Most listened**, **Least listened** and **Most played** use the replay
counts already saved in this browser. For example, **≈ 3 listens** means
you played at least half the sections of the video three or more times.
Repeating a short chorus alone won't add another listen. Pausing history
pauses counting. Clearing history erases the counts.

On **All**, blocks can bring videos forward from later pages. Each video
uses one place on the page and appears once. Empty blocks disappear.
Topic filters and explicit sorts keep their own order, with Shorts grouped
separately. Admins can disable individual blocks under **Feed policy**.

## Hover previews

Hover over a downloaded video’s thumbnail to play it without sound.
Previews work on Home, in Downloads and other library feeds, on channel
pages, in search results and beside the Watch player. Move away or press
**Esc** to stop. Hovering leaves your watch history and saved position
unchanged. Suggestions without a local video keep their still image.

Under **Settings → Recommendations**, both switches start on for your account.

- **Hover previews** turns muted playback on or off.
- **Preview delay (seconds)** defaults to 2. Enter a value from 0 to 60
  with up to two decimal places, such as 1.25. Use 0 to start immediately.
- **Continue from preview** opens the video at the preview time when you
  click it. For example, clicking at **1:20** starts the player at 80 seconds.
  Turn this off or click the title to use your usual playback position.

## Infinite scroll

**Settings → Recommendations → Home → Infinite scroll** starts on for
each account. As you approach the end of a list, MyTube shows more videos
on Home, in library feeds, on channels, in local search results and beside
the Watch player. Choose **Off** and **Save preferences** to use
**Previous** and **Next** on Home and **Show more** elsewhere.

To turn it off for a group or one person, open **Admin panel → Feed policy**.
Under **Apply to**, choose a category or account and select **Load settings**.
Set **Infinite scroll** to **Disable** and select **Save policy**.
Choose **Inherit** to remove that restriction. The member’s saved choice
applies again once all restrictions are lifted.

## Home pages

By default, Home ranks videos by points, shuffles groups of 200 and shows
50 videos per page, including any [Home blocks](#home-blocks).
With blocks off, page 5 starts the next group of 200. Pages keep the
same order until you reload Home.

Under **Settings → Recommendations → Home**, set **Shuffle count** and
**Videos per page** independently. A page can finish one group and start
the next. Use a shuffle count of 1 to keep score order, or choose
**Shuffle all** to ignore scores. Topic filters keep the current order.
Sorts such as **Most viewed** take priority.

### Recommendation diversity

Turn on **Settings → Recommendations → Home → Recommendation diversity**
to give less frequent creators and tags a chance to move up. It starts
off. **Shuffle all** skips scoring, and Watch suggestions are unaffected.

- **Creator repetition penalty** starts at 2 points. If five earlier
  videos are by the same creator, the video loses 10 points.
- **Tag repetition penalty** starts at 0.1 points per repeat. If one tag
  appeared three times and another twice, the video loses 0.5 points.
  Topics count as tags. Each distinct tag counts once per video.

Set either penalty from 0 to 20 with up to two decimal places. Zero
turns that penalty off. **Score details → High** shows the repeat counts.

Home considers ten shuffle groups at a time. With the defaults, it checks
the top 2,000 videos in their original score order, applies the penalties,
then shuffles the best 200 for the next four pages. The remaining 1,800
compete with the next 200. Each round starts from the original scores
and counts repeats in the last ten finalized groups plus the candidates
ahead of each video. Earlier pages keep their order.

## Do not suggest

On a suggestion’s menu choose **Not interested** to hide a video, or
**Don’t recommend channel** to hide a creator. Under **Settings →
Recommendations**, remove an exclusion or add a video ID, channel ID,
handle or name. Prefix Nico video IDs with `nv:`. These choices follow
your account. MyTube matches known channel IDs to their handles. A video
with no creator information can only be hidden individually.
Direct links, searches, library feeds and playlists still
work. **Restore hidden suggestions** on Home clears personal exclusions.

**Admin panel → Feed policy** applies exclusions to all members, a category
or an account. Each entry can be visible as a locked rule or hidden from
their settings. Members cannot remove either type. The first account
keeps full access.

## Points

On Home and Watch, the bottom left of a ranked thumbnail shows its score
before shuffling. Hover over the points or focus the video link with the
keyboard to see how the score adds up. Press Escape to close the details.
Clicking the points opens the video. Unranked lists and **Shuffle all**
on Home have no scores.

Choose **Settings → Recommendations → Score details** for your account.
**Low** shows the rule that changed the score the most. **Medium** (the
default) shows the top three and combines the rest. **High** shows each
contributing rule’s weight, match percentage and points. The display
rounds numbers after ranking.

On a video, open **…more → Recommendation score** in the description.
For a Home or related suggestion, you’ll see its original score and rank
before topic filters or shuffling. **Top contributing videos** lists the
largest net contributions first. Expand a video to see its share of each
comparison rule. Those points are already included in the rule totals.
**Show details** explains each active rule, including zero matches.
Thumbnail detail preferences only affect the tooltips.

The browser carries the score to the player. If you open a direct link
or the original score is unavailable, expanding the section calculates
the video’s current Home score. Videos outside your Home suggestions
and **Shuffle all** have no Home score.

Under **Recommendations**, use sliders or check **Advanced user** to
enter exact values. Set a rule to zero to skip it or give it negative
points to move matches down. **Feed policy** lets the admin disable a rule
or limit its range. Account, category and site limits all apply. If their
ranges do not overlap, that rule is off.

For discovery, raise **Low view count** under **Scoring rules** and save
your preferences. It starts at 0 and works independently of **High view
count** on Home and Watch. Videos earn full points at zero views, about
half at 100 views and none at 10,000 views or more. Videos with an
unknown view count earn no points from either rule.

By default Home uses the 20 most recent plays and counts each liked
video twice. Both settings can be set to zero. History, likes,
subscriptions without [upload notifications](browsing.md#upload-notifications)
and playback positions stay in this browser. The ranking
uses the videos available in the feed as references and skips matching
a video to itself.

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
  counts earn no points. Ties keep the original order before shuffling.

## Optional telemetry

All 11 rules start off. An admin can choose **Allow** for a rule in
**Feed policy** for all members, a category or one account. Any applicable
**Disable** blocks it. For the admin’s own account, use **All members**.
Each person then opts in under **Recommendations → Telemetry**.

- **Use and record** saves new samples and uses the selected points.
- **Record only** keeps collecting samples without affecting scores.
- **Stop and keep data** pauses the rule. **Stop and erase data** also
  deletes its samples. Choose one of these options or **Record only**
  when reducing an active rule to zero.
- **Clear data** or **Clear all telemetry** deletes samples without
  changing consent. Reload open players after a change. Old recording
  permissions expire when you clear data or change a rule’s mode.
  If an admin removes access, recording stops and MyTube asks what to
  keep. Restoring access alone does not restart recording.

This instance stores up to 300 recent samples per account per rule.
Each associates a play or comment ID with a video ID and a number.
Playlist frequency also records the playlist ID. Clearing samples leaves
your browser’s history, comments, ratings and playback positions intact.

Completion compares the fraction actually played with your average.
Fatigue and emerging interests compare recent engagement with earlier
plays. Time preferences use local four-hour periods, weekdays and calendar
quarters. Resumes count returns to a saved position. Search conversion
counts results watched for 30 seconds or half the video, whichever comes
first. It matches subjects and title words without storing search terms.

Comment sentiment uses a small word and emoji list with simple negation.
It can miss sarcasm and unfamiliar languages. Only the score of a new or
edited local comment is sent. Audience alignment compares how much you
watch with reactions among the first 50 downloaded comments. Both rules
require permission to view comments.

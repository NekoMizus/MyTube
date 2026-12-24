"""Keep watch suggestions and playback offsets from yt-dlp's YouTube response."""

import re
import sys

from yt_dlp import YoutubeDL, parse_options
from yt_dlp.extractor.youtube import YoutubeIE as BaseYoutubeIE, YoutubeTabIE
from yt_dlp.utils import traverse_obj

if __package__:
    from .timed_comments import playback_time
else:
    from timed_comments import playback_time


def lockup(model, tab):
    entry = tab._extract_lockup_view_model(model)
    if not entry:
        return
    # Compact cards sometimes put the channel link on the avatar and abbreviate the age.
    meta = traverse_obj(model, ("metadata", "lockupMetadataViewModel", {dict}))
    owner = traverse_obj(meta, ("image", "decoratedAvatarViewModel", "rendererContext", "commandContext",
                                "onTap", "innertubeCommand", "browseEndpoint", {dict}))
    rows = traverse_obj(meta, ("metadata", "contentMetadataViewModel", "metadataRows", {list}))
    if owner and not entry.get("channel_id"):
        entry["channel_id"] = owner.get("browseId")
        entry["channel"] = traverse_obj(rows, (0, "metadataParts", 0, "text", "content", {str}))
        entry["uploader_id"] = (owner.get("canonicalBaseUrl") or "").removeprefix("/")
    if not entry.get("timestamp"):
        age = traverse_obj(rows, (-1, "metadataParts", -1, "accessibilityLabel", {str}))
        entry["timestamp"] = tab._parse_time_text(age, report_failure=False)
    return entry


def suggestion_items(item, tab):
    if model := item.get("lockupViewModel"):
        if model.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO":
            yield lockup(model, tab)
    elif compact := item.get("compactVideoRenderer"):
        yield tab._extract_video(compact)
    else:
        shelf = traverse_obj(item, ("reelShelfRenderer", "items", {list})) or [item]
        for row in shelf:
            if isinstance(row, dict) and ("shortsLockupViewModel" in row or "reelItemRenderer" in row):
                for entry in tab._rich_entries({"content": row}):
                    yield {**entry, "is_short": True}


def suggestions(data, tab):
    results = traverse_obj(data, ("contents", "twoColumnWatchNextResults", "secondaryResults",
                                  "secondaryResults", "results", {list})) or []
    for section in results:
        for item in traverse_obj(section, ("itemSectionRenderer", "contents", {list})) or [section]:
            if not isinstance(item, dict):
                continue
            for entry in suggestion_items(item, tab):
                if not entry or not re.fullmatch(r"[\w-]{11}", entry.get("id") or ""):
                    continue
                if "/shorts/" in (entry.get("url") or ""):
                    entry["is_short"] = True
                fields = ("id", "title", "channel", "channel_id", "uploader_id",
                          "duration", "view_count", "timestamp", "is_short")
                yield {key: entry[key] for key in fields if entry.get(key) is not None}


class YoutubeIE(BaseYoutubeIE):
    def _extract_comment(self, entities, parent=None):
        comment = super()._extract_comment(entities, parent)
        properties = traverse_obj(entities, (..., "payload", "commentEntityPayload", "properties", {dict}),
                                  get_all=False)
        if comment and properties and (time := playback_time(properties)) is not None:
            comment["playback_time"] = time
        return comment

    def _extract_comment_old(self, comment_renderer, parent=None):
        comment = super()._extract_comment_old(comment_renderer, parent)
        if comment and (time := playback_time(comment_renderer)) is not None:
            comment["playback_time"] = time
        return comment

    def _download_initial_data(self, *args, **kwargs):
        data = super()._download_initial_data(*args, **kwargs)
        try:
            self.related = list(suggestions(data, YoutubeTabIE(self._downloader)))
        except (AttributeError, KeyError, TypeError, ValueError, IndexError):
            # Optional renderer fields can change independently of the video extractor.
            self.report_warning("Could not parse related videos")
        return data

    def _real_extract(self, url):
        self.related = []
        result = super()._real_extract(url)
        if self.related:
            result["related"] = self.related
        return result


if __name__ == "__main__":
    parsed = parse_options(sys.argv[1:])
    with YoutubeDL(parsed.ydl_opts, auto_init=False) as ydl:
        ydl.add_info_extractor(YoutubeIE())
        sys.exit(ydl.download(parsed.urls))

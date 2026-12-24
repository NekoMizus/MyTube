"""Playback offsets and yt-dlp's line-delimited YouTube chat replays."""

import json
import math


def playback_time(row):
    """Return seconds into the video. A comment's timestamp is its publication date."""
    for field, scale in (
        ("playback_time", 1), ("video_time", 1), ("time_in_seconds", 1),
        ("start_time", 1), ("startTimeSeconds", 1), ("videoTimeSeconds", 1),
        ("videoOffsetTimeMsec", 1000), ("video_offset_time_msec", 1000),
        ("vposMs", 1000), ("vpos", 100),
    ):
        value = row.get(field)
        if type(value) not in (float, int, str):
            continue
        try:
            seconds = float(value) / scale
        except (ValueError, OverflowError):
            continue
        if math.isfinite(seconds) and seconds >= 0:
            return seconds


def message_text(message):
    if not isinstance(message, dict):
        return ""
    if isinstance(message.get("simpleText"), str):
        return message["simpleText"].strip()
    runs = message.get("runs")
    if not isinstance(runs, list):
        return ""
    parts = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        if isinstance(run.get("text"), str):
            parts.append(run["text"])
        elif isinstance(emoji := run.get("emoji"), dict):
            shortcuts = emoji.get("shortcuts")
            label = emoji.get("emojiId")
            if (emoji.get("isCustomEmoji") or not label) and isinstance(shortcuts, list) and shortcuts:
                label = shortcuts[0]
            if isinstance(label, str):
                parts.append(label)
    return "".join(parts).strip()


def replay_messages(record):
    replay = record.get("replayChatItemAction") if isinstance(record, dict) else None
    if not isinstance(replay, dict) or not isinstance(replay.get("actions"), list):
        return
    # yt-dlp uses the outer offset for chat saved during a live broadcast.
    time = playback_time(replay if "videoOffsetTimeMsec" in replay else record)
    if time is None:
        return
    for action in replay["actions"]:
        add = action.get("addChatItemAction") if isinstance(action, dict) else None
        item = add.get("item") if isinstance(add, dict) else None
        if not isinstance(item, dict):
            continue
        renderer = (item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
                    or item.get("liveChatMembershipItemRenderer"))
        if isinstance(renderer, dict) and (body := message_text(renderer.get("message"))):
            yield renderer.get("id"), time, body


def read_chat(path):
    """Keep messages in replay order, ignoring unrelated actions and duplicate fragments."""
    if path.is_symlink() or not path.is_file():
        return None
    messages = {}
    clear = False
    try:
        with path.open("rb") as stream:
            for line in stream:
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if record == []:
                    clear = True
                for key, time, body in replay_messages(record):
                    if not isinstance(key, str) or not key:
                        key = len(messages)
                    messages.setdefault(key, (time, body))
    except OSError:
        return None
    return messages.values() if messages or clear else None

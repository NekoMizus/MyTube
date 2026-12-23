"""Stable catalog keys, filenames and upstream addresses for the two video sources."""

import re

YOUTUBE_ID = re.compile(r"[a-zA-Z0-9_-]{11}")
SHORT_URL = re.compile(rf"(?:(?:https?://)?(?:(?:www|m)\.)?youtube\.com)?/shorts/({YOUTUBE_ID.pattern})/?(?:[?#].*)?")
NICO_ID = re.compile(r"(?:[a-z]{2})?[0-9]{1,18}")
VIDEO_ID = re.compile(rf"(?:{YOUTUBE_ID.pattern}|nv:{NICO_ID.pattern})")


def source(key):
    return "nv" if key.startswith("nv:") else "yt"


def remote_thumbnail(key):
    return f"https://i.ytimg.com/vi/{key}/mqdefault.jpg" if YOUTUBE_ID.fullmatch(key) else ""


def folder_name(key):
    return "nv" + key[3:] if source(key) == "nv" else "yt" + key


def folder_key(folder):
    name = folder.name
    if name.startswith("yt") and YOUTUBE_ID.fullmatch(name[2:]):
        return name[2:]
    if name.startswith("nv") and NICO_ID.fullmatch(name[2:]):
        return "nv:" + name[2:]
    raise ValueError("Unknown video folder")


def video_url(key):
    if not VIDEO_ID.fullmatch(key):
        raise ValueError("Unknown video")
    if source(key) == "nv":
        return "https://www.nicovideo.jp/watch/" + key[3:]
    return "https://www.youtube.com/watch?v=" + key

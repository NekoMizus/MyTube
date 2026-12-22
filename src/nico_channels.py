"""Flat Nico profile and upload data. Avoid a watch extraction for every upload."""

from datetime import datetime
import re

import requests
from yt_dlp import YoutubeDL

from .providers import listing_options
from .sources import NICO_ID

NICO = "https://www.nicovideo.jp/user/"
CHANNEL = "https://ch.nicovideo.jp/"
HEADERS = {"X-Frontend-ID": "6", "X-Frontend-Version": "0"}


def creator_url(path):
    match = re.fullmatch(r"(?:nv:|(?:https?://)?(?:www\.)?nicovideo\.jp/user/)([0-9]{1,18})(?:/video)?/?", path)
    if match:
        return NICO + match[1]
    match = re.fullmatch(r"(?:nv:ch:|(?:https?://)?ch\.nicovideo\.jp/)([a-zA-Z0-9_-]{1,80})(?:/video)?/?", path)
    if match:
        return CHANNEL + match[1] + "/video"
    if re.fullmatch(r"nv:ch[0-9]{1,18}", path):
        return CHANNEL + path[3:] + "/video"


def api(path, **params):
    response = requests.get("https://nvapi.nicovideo.jp/" + path, headers=HEADERS,
                            params=params, timeout=(5, 20), allow_redirects=False)
    response.raise_for_status()
    data = response.json().get("data")
    if not isinstance(data, dict):
        raise ValueError("Missing Nico data")
    return data


def listing(video):
    key = video["id"]
    if not NICO_ID.fullmatch(key):
        raise ValueError("Invalid Nico video")
    counts = video.get("count") or {}
    images = video.get("thumbnail") or {}
    timestamp = video.get("registeredAt")
    return {
        "id": "nv:" + key, "title": video.get("title"), "description": video.get("shortDescription"),
        "view_count": counts.get("view"), "like_count": counts.get("like"), "comment_count": counts.get("comment"),
        "duration": video.get("duration"), "thumbnail": images.get("nHdUrl") or images.get("largeUrl"),
        "timestamp": int(datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp()) if timestamp else None,
    }


def user_data(url, action):
    uid = url.rsplit("/", 1)[1]
    key = "nv:" + uid
    info, entries = {}, {}
    if action != "videos":
        user = api("v1/users/" + uid)["user"]
        if str(user["id"]) != uid:
            raise ValueError("Unexpected Nico creator")
        banner = user.get("coverImage") or {}
        info = {
            "channel": user["nickname"], "description": user.get("strippedDescription"),
            "uploader_id": uid, "channel_follower_count": user.get("followerCount"),
            "thumbnails": [
                {"id": "avatar_uncropped", "url": (user.get("icons") or {}).get("large")},
                {"id": "banner_uncropped", "url": banner.get("url") if isinstance(banner, dict) else banner},
            ],
        }
    if action in ("add", "videos"):
        page = 1
        while True:
            data = api(f"v2/users/{uid}/videos", sortKey="registeredAt", sortOrder="desc", pageSize=100, page=page)
            for item in data["items"]:
                row = listing(item["essential"])
                entries[row["id"]] = row
            if page * 100 >= data["totalCount"]:
                break
            if not data["items"]:
                raise ValueError("Incomplete Nico uploads")
            page += 1
    return key, info, entries


def channel_data(url, action):
    if url.startswith(NICO):
        return user_data(url, action)
    slug = url.split("/")[-2]
    key = ("nv:" if re.fullmatch(r"ch[0-9]+", slug) else "nv:ch:") + slug
    videos = action in ("add", "videos")
    with YoutubeDL(listing_options("channel", videos=videos)) as ydl:
        info = ydl.extract_info(url, download=False, ie_key="NiconicoChannel")
    entries = {}
    if videos:
        for item in info["entries"]:
            video_id = item.get("id") or item["url"].split("?")[0].rsplit("/", 1)[-1]
            if not NICO_ID.fullmatch(video_id):
                raise ValueError("Unexpected channel item")
            entries["nv:" + video_id] = item
    return key, info, entries

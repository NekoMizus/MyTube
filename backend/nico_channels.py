"""Flat Nico profile and upload data. Avoid a watch extraction for every upload."""

from datetime import datetime, timedelta, timezone
import re
from urllib.parse import urljoin

import requests
from yt_dlp.utils import (clean_html, extract_attributes, get_element_by_attribute, get_element_html_by_class,
                          get_elements_html_by_class, parse_count, parse_duration)

from .downloader import check_response, pace_request
from .downloader_cookies import cookie_header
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


def fetch(url, params, headers=None):
    headers = dict(headers or {})
    if cookie := cookie_header(url):
        headers["Cookie"] = cookie
    pace_request()
    response = requests.get(url, headers=headers, params=params, timeout=(5, 20), allow_redirects=False)
    check_response(response)
    return response


def api(path, **params):
    response = fetch("https://nvapi.nicovideo.jp/" + path, params, HEADERS)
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


def channel_page(url, page):
    # A numeric channel URL can redirect to the channel's public slug.
    for _ in range(3):
        response = fetch(url, {"page": page})
        if response.status_code == 200:
            return url, response.content.decode("utf-8")
        if not response.is_redirect:
            raise OSError("Nico channel unavailable")
        url = creator_url(urljoin(url, response.headers["Location"]).partition("?")[0])
        if not url or not url.startswith(CHANNEL):
            raise ValueError("Unexpected channel redirect")
    raise OSError("Too many channel redirects")


def channel_profile(page):
    attrs = (extract_attributes(tag) for tag in re.findall(r"<meta\s[^>]+>", page, re.I))
    meta = {tag.get("property"): tag.get("content") for tag in attrs}
    channel = re.search(r"""content\.channel_id\s*=\s*['"](ch\d{1,18})['"]""", page)
    name = meta.get("og:site_name")
    if not channel or not name:
        raise ValueError("Unexpected Nico channel profile")
    images = [{"id": "avatar_uncropped", "url": meta.get("og:image")}]
    banner = re.search(r"""section\.site_body\s*\{[^}]*background-image:\s*url\(['"]?(https://[^'")]+)""", page)
    if banner:
        images.append({"id": "banner_uncropped", "url": banner[1]})
    return "nv:" + channel[1], {"channel": name, "description": meta.get("og:description"), "thumbnails": images}


def channel_video(card):
    url = extract_attributes(card).get("href", "")
    key = url.partition("?")[0].rsplit("/", 1)[-1]
    if not NICO_ID.fullmatch(key):
        raise ValueError("Unexpected Nico channel item")
    image = re.search(r"<img\s[^>]+>", card)
    attrs = extract_attributes(image[0]) if image else {}
    heading = re.search(r"<h3[^>]*>(.*?)</h3>", card, re.S)
    counts = [parse_count(value) for value in re.findall(r"<dd>([^<]+)</dd>", card)]
    description = re.search(r"<p>(.*?)</p>", card, re.S)
    item = {
        "id": "nv:" + key, "title": attrs.get("alt") or (clean_html(heading[1]) if heading else None),
        "thumbnail": attrs.get("data-src") or attrs.get("src"),
        "duration": parse_duration(get_element_by_attribute("data-style", "videoLength", card)),
        "description": clean_html(description[1]) if description else None,
        **dict(zip(("view_count", "comment_count"), counts)),
    }
    if date := re.search(r"(\d{4}/\d{2}/\d{2})(?:\(.\))? (\d{2}:\d{2})", card):
        local = datetime.strptime(date[1] + " " + date[2], "%Y/%m/%d %H:%M")
        item["timestamp"] = int(local.replace(tzinfo=timezone(timedelta(hours=9))).timestamp())
    return item


def channel_data(url, action):
    if url.startswith(NICO):
        return user_data(url, action)
    # The generic Nico channel extractor returns only watch links. Each listing page
    # also contains the profile, artwork and flat video summaries, including on page one.
    url, page = channel_page(url, 1)
    key, profile = channel_profile(page)
    entries = {}
    if action in ("add", "videos"):
        number = 1
        while True:
            before = len(entries)
            for card in get_elements_html_by_class("watchLink", page):
                row = channel_video(card)
                entries[row["id"]] = row
            next_link = get_element_html_by_class("next", page)
            if not next_link or extract_attributes(next_link).get("aria-disabled") != "false":
                break
            if len(entries) == before:
                raise ValueError("Incomplete Nico channel listing")
            number += 1
            url, page = channel_page(url, number)
            if channel_profile(page)[0] != key:
                raise ValueError("Unexpected channel page")
    return key, profile, entries

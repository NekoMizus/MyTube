"""Read sponsor timings from SponsorBlock without sending the full YouTube ID."""

from functools import lru_cache
from hashlib import sha256
import json
from time import monotonic

import requests


def sponsor_segments(video_id):
    # Share successful lookups across viewers for up to an hour. Failures can retry on reload.
    try:
        return _lookup(video_id, int(monotonic() // 3600))
    except (requests.RequestException, ValueError, RecursionError):
        return None


@lru_cache(maxsize=256)
def _lookup(video_id, hour):
    prefix = sha256(video_id.encode()).hexdigest()[:4]
    with requests.get(f"https://sponsor.ajay.app/api/skipSegments/{prefix}",
                      params={"category": "sponsor", "actionType": "skip"},
                      stream=True, timeout=(3, 5), allow_redirects=False) as response:
        if response.status_code == 404:
            return []
        if response.status_code != 200:
            raise ValueError("SponsorBlock unavailable")
        body = bytearray()
        for chunk in response.iter_content(65536):
            body.extend(chunk)
            if len(body) > 512 * 1024:
                raise ValueError("SponsorBlock response too large")

    videos = json.loads(body)
    if not isinstance(videos, list):
        raise ValueError("Invalid SponsorBlock response")
    for video in videos:
        if isinstance(video, dict) and video.get("videoID") == video_id:
            return _segments(video.get("segments"))
    return []


def _segments(rows):
    if not isinstance(rows, list):
        raise ValueError("Invalid SponsorBlock segments")
    segments = []
    for row in rows:
        if not isinstance(row, dict) or row.get("category") != "sponsor" or row.get("actionType") != "skip":
            continue
        interval = row.get("segment")
        if not isinstance(interval, list) or len(interval) != 2:
            continue
        start, end = interval
        duration = row.get("videoDuration", 0)
        if all(type(t) in (int, float) and 0 <= t < 2**31 for t in (start, end, duration)) and start < end:
            segments.append({"start": start, "end": end, "duration": duration})
    return sorted(segments, key=lambda item: item["start"])

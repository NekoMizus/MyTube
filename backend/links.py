"""Shareable website paths in resource data, even when the site isn't mounted."""

from urllib.parse import quote, urlencode

from flask import request


def _link(path, **query):
    return quote(request.script_root) + path + "?" + urlencode(query, safe=":@/")


def watch_link(video_id, **context):
    return _link("/watch", v=video_id, **context)


def playlist_link(key):
    return _link("/playlist", p=key)


def channel_link(key):
    return _link("/", channel=key)


def website_asset(key, asset):
    """Relative to the frontend that authenticates and streams each request."""
    if asset == "artwork":
        return "/thumbnails/" + quote(key, safe=":")
    return "/media/" + quote(key, safe=":") + "/" + quote(asset, safe=":")

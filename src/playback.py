"""Diagnostics for local playback."""

import json
import subprocess

from flask import Blueprint, abort, request

from .accounts import database
from .catalog import AUDIO, QUALITY, public_asset
from .sources import VIDEO_ID, folder_name
from .storage import video_folder

playback = Blueprint("playback", __name__)


@playback.get("/watch/<video_id>/stats")
def stats(video_id):
    """Probe just the selected local tracks, never a supplied path or URL."""
    if not VIDEO_ID.fullmatch(video_id):
        abort(404)
    row = database().execute("SELECT original FROM videos WHERE id = ?", (video_id,)).fetchone()
    if not row or not row["original"]:
        abort(404)
    folder = video_folder(video_id)
    name = request.args.get("file", row["original"])
    prefix = folder_name(video_id) + "."
    if name != row["original"] and not QUALITY.fullmatch(name.removeprefix(prefix)):
        abort(404)
    asset = public_asset(folder.parent, video_id, name)
    if not asset:
        abort(404)
    audio = None
    if dub := request.args.get("dub"):
        audio = public_asset(folder.parent, video_id, dub) if AUDIO.fullmatch(dub.removeprefix(prefix)) else None
        if not audio:
            abort(404)
    result = probe(asset)
    result["size"] = asset.stat().st_size
    if audio:
        result["audio"] = probe(audio).get("audio")
    return result


def probe(asset):
    try:
        output = subprocess.run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-format_whitelist",
            "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,ogg,mp3", "-show_entries",
            "stream=codec_type,codec_name,color_space,color_transfer,color_primaries,pix_fmt",
            "-of", "json", str(asset),
        ], capture_output=True, check=True, timeout=5)
        streams = json.loads(output.stdout)["streams"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return {}
    result = {}
    for stream in streams:
        kind = stream.get("codec_type")
        if kind not in ("video", "audio") or kind in result:
            continue
        result[kind] = stream.get("codec_name")
        if kind == "video":
            fields = ("color_primaries", "color_transfer", "color_space", "pix_fmt")
            result["color"] = " / ".join(dict.fromkeys(stream[k] for k in fields if stream.get(k)))
    return result

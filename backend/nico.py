"""yt-dlp entry point for Nico. Its normal extractor requests comments even for metadata."""

import sys

from yt_dlp import YoutubeDL, parse_options
from yt_dlp.extractor.niconico import NiconicoIE


class NicoVideoIE(NiconicoIE):
    def _download_comment_data(self, video_id, api_data):
        if self.get_param("subtitleslangs") == ["comments"]:
            return super()._download_comment_data(video_id, api_data)
        return None

    def _extract_formats(self, api_data, video_id):
        if self.get_param("skip_download"):
            return []
        return super()._extract_formats(api_data, video_id)


if __name__ == "__main__":
    parsed = parse_options(sys.argv[1:])
    with YoutubeDL(parsed.ydl_opts, auto_init=False) as ydl:
        ydl.add_info_extractor(NicoVideoIE())
        sys.exit(ydl.download(parsed.urls))

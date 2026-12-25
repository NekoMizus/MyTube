"""yt-dlp entry point for Nico. Its normal extractor requests comments even for metadata."""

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
    if __package__:
        from .yt_worker import run
    else:
        from yt_worker import run

    run(NicoVideoIE)

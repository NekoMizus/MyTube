"""Source backpressure shared by the API and standalone download workers."""

from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import time


class SourceBusy(Exception):
    """Stop the job instead of trying another reader against the same source."""

    def __init__(self, retry_after=None):
        super().__init__("The source asked MyTube to slow down. Try again later.")
        self.delay = 0
        if retry_after:
            try:
                seconds = (int(retry_after) if retry_after.isascii() and retry_after.isdecimal()
                           else parsedate_to_datetime(retry_after).timestamp() - time())
                self.delay = max(0, min(86400, seconds))
            except (ValueError, TypeError, OverflowError, OSError):
                pass  # Fall back to the configured failure delay.


@contextmanager
def check_worker_delay(directory):
    """A child can signal throttling even when its library wraps or handles the error."""
    try:
        yield
    finally:
        marker = Path(directory) / "retry-after"
        if marker.is_file():
            raise SourceBusy(marker.read_text(encoding="utf-8"))

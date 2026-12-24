"""Install API routes without changing the website's session or error handling."""

import logging
import re

from werkzeug.exceptions import HTTPException

from .access import settings
from .common import api, cors, http_error
from . import catalog, downloads, identity, playlists, schema


def redact_query(record):
    # The development server logs the raw request line, including signed links.
    message = record.getMessage()
    if "/api/v1/" in message and "?" in message:
        record.msg = re.sub(r"(/api/v1/[^?\s]*)\?\S+", r"\1", message)
        record.args = ()
    return True


def init_api(app):
    app.register_blueprint(settings)
    app.register_blueprint(api)
    app.register_error_handler(HTTPException, http_error)
    app.after_request(cors)
    logging.getLogger("werkzeug").addFilter(redact_query)

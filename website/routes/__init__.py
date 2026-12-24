"""Browser pages and compatibility routes."""

from flask import abort, request


def legacy_json(optional):
    """Older clients sent null instead of omitting an optional field."""
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    if data.get(optional) is None:
        data.pop(optional, None)
    return data

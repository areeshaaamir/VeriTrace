"""Helper for service-to-service calls so the ID keeps travelling downstream."""
from __future__ import annotations

from ..settings import REQUEST_ID_HEADER
from .request_id import get_request_id


def outgoing_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    request_id = get_request_id()
    if request_id:
        headers[REQUEST_ID_HEADER] = request_id
    return headers

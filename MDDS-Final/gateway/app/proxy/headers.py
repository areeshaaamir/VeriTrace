"""Header filtering for proxied requests/responses."""
from __future__ import annotations

from typing import Mapping

_SKIP_REQUEST = {"host", "connection", "content-length", "transfer-encoding", "x-request-id"}
_SKIP_RESPONSE = {"connection", "content-length", "content-encoding",
                  "transfer-encoding", "x-request-id"}


def filter_request_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in _SKIP_REQUEST}


def filter_response_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in _SKIP_RESPONSE}

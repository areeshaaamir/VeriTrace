"""ASGI middleware: attach/keep X-Request-ID and echo it in the response."""
from __future__ import annotations

from starlette.datastructures import Headers, MutableHeaders

from ..settings import REQUEST_ID_HEADER
from .request_id import reset_request_id, resolve_request_id, set_request_id


class CorrelationIdMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get(REQUEST_ID_HEADER)
        request_id = resolve_request_id(incoming)

        token = set_request_id(request_id)
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            reset_request_id(token)

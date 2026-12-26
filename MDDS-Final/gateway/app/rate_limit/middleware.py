"""ASGI middleware: enforce tier limits, return 429 with retry headers."""
from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse

from ..identity import resolve_identity
from ..settings import RATE_LIMIT_EXEMPT_PATHS
from .headers import build_rate_limit_headers
from .limiter import InMemoryRateLimiter


class RateLimitMiddleware:
    def __init__(self, app, limiter: InMemoryRateLimiter):
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in RATE_LIMIT_EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        identity, tier = resolve_identity(Request(scope))
        result = self.limiter.check(identity, tier)
        headers = build_rate_limit_headers(result, tier)

        if not result.allowed:
            response = JSONResponse(
                status_code=429,
                content={
                    "detail": "Rate limit exceeded",
                    "tier": tier,
                    "retry_after_seconds": result.retry_after,
                },
                headers=headers,
            )
            await response(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                raw = message.setdefault("headers", [])
                for k, v in headers.items():
                    raw.append((k.lower().encode(), v.encode()))
            await send(message)

        await self.app(scope, receive, send_with_headers)

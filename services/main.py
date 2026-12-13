"""API Gateway entrypoint. Run: uvicorn app.main:app --port 8000"""
from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from .api import health, ping
from .correlation import CorrelationIdMiddleware, setup_logging
from .proxy import build_proxy_router
from .rate_limit import InMemoryRateLimiter, RateLimitMiddleware
from .settings import DOWNSTREAM_TIMEOUT_SECONDS, ROUTES


def create_app(
    limiter: InMemoryRateLimiter | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    routes: dict[str, str] | None = None,
) -> FastAPI:
    """`transport` lets tests plug in a fake/ASGI downstream (no real network)."""
    client = httpx.AsyncClient(transport=transport, timeout=DOWNSTREAM_TIMEOUT_SECONDS)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await client.aclose()

    app = FastAPI(title="Misinformation & Deepfake Detection - API Gateway", lifespan=lifespan)
    limiter = limiter or InMemoryRateLimiter()
    app.state.limiter = limiter

    # Last added = outermost: correlation wraps rate limiting, so 429s carry the ID.
    app.add_middleware(RateLimitMiddleware, limiter=limiter)
    app.add_middleware(CorrelationIdMiddleware)

    app.include_router(health.router)
    app.include_router(ping.router)
    # Catch-all proxy MUST be last so /health and /ping win.
    app.include_router(build_proxy_router(client, routes if routes is not None else ROUTES))
    return app


setup_logging()
app = create_app()

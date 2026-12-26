"""API Gateway entrypoint. Run: uvicorn app.main:app --port 8000"""
from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from .api import health, ping
from .api.verify import build_verify_router
from .cache import VerdictCache, connect_redis, warm_up
from .correlation import CorrelationIdMiddleware, setup_logging
from .orchestrator_client import OrchestratorClient
from .proxy import build_proxy_router
from .rate_limit import InMemoryRateLimiter, RateLimitMiddleware
from .settings import (CACHE_TTL_SECONDS, CACHE_VERSION, DOWNSTREAM_TIMEOUT_SECONDS,
                       ORCHESTRATOR_URL, REDIS_URL, ROUTES)


def create_app(
    limiter: InMemoryRateLimiter | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    routes: dict[str, str] | None = None,
    redis=None,
    cache_version: str = CACHE_VERSION,
    orchestrator_url: str = ORCHESTRATOR_URL,
) -> FastAPI:
    """`transport` and `redis` let tests plug in fakes (no real network)."""
    client = httpx.AsyncClient(transport=transport, timeout=DOWNSTREAM_TIMEOUT_SECONDS)
    redis = redis if redis is not None else connect_redis(REDIS_URL)
    cache = VerdictCache(redis, cache_version, CACHE_TTL_SECONDS)
    orchestrator = OrchestratorClient(client, orchestrator_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        warm_up()  # so the first photo is not slow
        yield
        await client.aclose()
        await redis.aclose()

    app = FastAPI(title="Misinformation & Deepfake Detection - API Gateway", lifespan=lifespan)
    limiter = limiter or InMemoryRateLimiter()
    app.state.limiter = limiter

    # Last added = outermost: correlation wraps rate limiting, so 429s carry the ID.
    app.add_middleware(RateLimitMiddleware, limiter=limiter)
    app.add_middleware(CorrelationIdMiddleware)

    app.include_router(health.router)
    app.include_router(ping.router)
    app.include_router(build_verify_router(cache, orchestrator))
    # Catch-all proxy MUST be last so /health, /ping and /verify win.
    app.include_router(build_proxy_router(client, routes if routes is not None else ROUTES))
    return app


setup_logging()
app = create_app()

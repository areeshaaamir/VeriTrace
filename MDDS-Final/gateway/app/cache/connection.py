"""Redis client with short timeouts, so a dead Redis cannot hold up requests."""
from __future__ import annotations

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff


def connect_redis(url: str) -> Redis:
    """Connects on first use, so the gateway also starts without Redis."""
    return Redis.from_url(url, socket_timeout=0.25, socket_connect_timeout=0.25,
                          retry=Retry(NoBackoff(), 1))

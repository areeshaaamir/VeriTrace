"""Build X-RateLimit-* and Retry-After headers from a limiter result."""
from __future__ import annotations

from .models import RateLimitResult


def build_rate_limit_headers(result: RateLimitResult, tier: str) -> dict[str, str]:
    headers = {
        "X-RateLimit-Limit": str(result.limit),
        "X-RateLimit-Remaining": str(result.remaining),
        "X-RateLimit-Reset": str(result.reset_after),
        "X-RateLimit-Tier": tier,
    }
    if not result.allowed:
        headers["Retry-After"] = str(result.retry_after)
    return headers

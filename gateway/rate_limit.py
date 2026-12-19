"""Tier-based rate limiting for the API Gateway (GW-01, acceptance criterion 2).

Sliding-window log: for each client we keep the times of its recent requests. A request is
allowed if fewer than `limit` requests were made in the last `window` seconds.

The counters are kept in memory, so the limits apply per gateway instance. With several
gateway instances, the same logic would keep its counters in Redis.
"""
import math
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from shared import correlation

from . import config


@dataclass(frozen=True)
class TierPolicy:
    name: str
    limit: int
    window_seconds: float

    @classmethod
    def parse(cls, name: str, spec: str) -> "TierPolicy":
        limit, window = spec.split("/")
        return cls(name, int(limit), float(window))


@dataclass
class RateDecision:
    allowed: bool
    tier: str
    limit: int
    remaining: int
    reset_after: float     # seconds until the oldest request leaves the window
    retry_after: int = 0   # whole seconds the client must wait (only when blocked)


class RateLimiter:
    def __init__(self, policies: dict[str, TierPolicy], clock=time.monotonic):
        self.policies = policies
        self.clock = clock
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, tier: str) -> RateDecision:
        policy = self.policies[tier]
        now = self.clock()
        with self._lock:
            hits = self._hits[f"{tier}:{key}"]
            while hits and now - hits[0] >= policy.window_seconds:
                hits.popleft()
            if len(hits) >= policy.limit:
                wait = policy.window_seconds - (now - hits[0])
                return RateDecision(False, tier, policy.limit, 0, wait, max(1, math.ceil(wait)))
            hits.append(now)
            reset = policy.window_seconds - (now - hits[0])
            return RateDecision(True, tier, policy.limit, policy.limit - len(hits), reset)

    def reset(self):
        with self._lock:
            self._hits.clear()


def default_limiter() -> RateLimiter:
    return RateLimiter({name: TierPolicy.parse(name, spec) for name, spec in config.TIER_LIMITS.items()})


def rate_headers(d: RateDecision) -> dict:
    h = {"X-RateLimit-Limit": str(d.limit), "X-RateLimit-Remaining": str(d.remaining),
         "X-RateLimit-Reset": str(math.ceil(d.reset_after)), "X-RateLimit-Tier": d.tier}
    if not d.allowed:
        h["Retry-After"] = str(d.retry_after)
    return h


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limiter: RateLimiter):
        super().__init__(app)
        self.limiter = limiter

    @staticmethod
    def identify(request: Request):
        """Returns (client key, tier) or None for an unknown API key."""
        api_key = request.headers.get("X-API-Key")
        if api_key:
            tier = config.API_KEYS.get(api_key)
            return (f"key:{api_key}", tier) if tier else None
        ip = request.client.host if request.client else "unknown"
        return (f"ip:{ip}", "free")

    async def dispatch(self, request: Request, call_next):
        if request.url.path in config.EXEMPT_PATHS:
            return await call_next(request)
        who = self.identify(request)
        if who is None:
            return JSONResponse({"detail": "Invalid API key.", "request_id": correlation.get()}, status_code=401)
        decision = self.limiter.check(*who)
        if not decision.allowed:
            return JSONResponse(
                {"detail": f"Rate limit exceeded for the {decision.tier} tier: {decision.limit} requests per "
                           f"{self.limiter.policies[decision.tier].window_seconds:g} s. Retry after {decision.retry_after} s.",
                 "request_id": correlation.get()},
                status_code=429, headers=rate_headers(decision))
        response = await call_next(request)
        for k, v in rate_headers(decision).items():
            response.headers[k] = v
        return response

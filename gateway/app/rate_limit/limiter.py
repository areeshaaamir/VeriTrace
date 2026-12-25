"""In-memory sliding-window limiter (thread-safe, injectable clock).

State lives in process memory: per gateway instance. A Redis-backed class with
the same `check()` signature can replace it later.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable, Mapping

from ..tiers import DEFAULT_TIER, TIERS, TierPolicy
from .models import RateLimitResult


class InMemoryRateLimiter:
    def __init__(
        self,
        tiers: Mapping[str, TierPolicy] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._tiers = dict(tiers or TIERS)
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def policy_for(self, tier: str) -> TierPolicy:
        return self._tiers.get(tier) or self._tiers[DEFAULT_TIER]

    def check(self, key: str, tier: str) -> RateLimitResult:
        policy = self.policy_for(tier)
        now = self._clock()
        cutoff = now - policy.window

        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()

            if len(hits) < policy.limit:
                hits.append(now)
                return RateLimitResult(
                    allowed=True,
                    limit=policy.limit,
                    remaining=policy.limit - len(hits),
                    retry_after=0,
                    reset_after=max(1, math.ceil(hits[0] + policy.window - now)),
                )

            wait = max(1, math.ceil(hits[0] + policy.window - now))
            return RateLimitResult(False, policy.limit, 0, wait, wait)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

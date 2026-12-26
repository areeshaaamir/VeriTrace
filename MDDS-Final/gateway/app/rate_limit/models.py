from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int   # seconds until a slot frees up (0 when allowed)
    reset_after: int   # seconds until the window fully clears

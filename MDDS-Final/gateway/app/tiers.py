"""Tier definitions: how many requests each tier may send per time window."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TierPolicy:
    limit: int      # max requests ...
    window: float   # ... per this many seconds


DEFAULT_TIER = "anonymous"

TIERS: dict[str, TierPolicy] = {
    "anonymous": TierPolicy(limit=5, window=60),
    "free": TierPolicy(limit=20, window=60),
    "premium": TierPolicy(limit=100, window=60),
    "admin": TierPolicy(limit=500, window=60),
}

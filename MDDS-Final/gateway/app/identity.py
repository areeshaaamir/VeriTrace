"""Who is calling and which tier are they? (STUB for Sprint 1)

Replace STUB_API_KEYS lookup with JWT / auth-service validation later.
"""
from __future__ import annotations

from starlette.requests import Request

from .settings import API_KEY_HEADER
from .tiers import DEFAULT_TIER

# STUB identity store: API key -> (user_id, tier)
STUB_API_KEYS: dict[str, tuple[str, str]] = {
    "free-key-123": ("user-free-1", "free"),
    "premium-key-123": ("user-premium-1", "premium"),
    "admin-key-123": ("user-admin-1", "admin"),
}


def resolve_identity(request: Request) -> tuple[str, str]:
    """Return (identity_key, tier). Unknown/missing key -> anonymous by client IP."""
    api_key = request.headers.get(API_KEY_HEADER)
    if api_key and api_key in STUB_API_KEYS:
        user_id, tier = STUB_API_KEYS[api_key]
        return f"user:{user_id}", tier
    ip = request.client.host if request.client else "unknown"
    return f"ip:{ip}", DEFAULT_TIER

"""Gateway-wide constants and routing table (Sprint 1: hard-coded)."""
from __future__ import annotations

import os

REQUEST_ID_HEADER = "X-Request-ID"
API_KEY_HEADER = "X-API-Key"

# Paths that never consume rate-limit quota.
RATE_LIMIT_EXEMPT_PATHS = frozenset({"/health", "/docs", "/redoc", "/openapi.json"})

# Path prefix -> downstream base URL (stubs until the real services exist).
ROUTES: dict[str, str] = {
    "/api/v1/image-forensics": "http://image-forensics:8001",
    "/api/v1/misinfo": "http://misinfo:8002",
}

DOWNSTREAM_TIMEOUT_SECONDS = 60.0

# LangGraph Orchestrator, called by /api/v1/verify on a cache miss.
ORCHESTRATOR_URL = os.getenv("ORCHESTRATOR_URL", "http://localhost:8001")

# Verdict cache. Change CACHE_VERSION after a model update to drop old verdicts.
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CACHE_VERSION = os.getenv("CACHE_VERSION", "v1")
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "86400"))

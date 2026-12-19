"""Gateway-wide constants and routing table (Sprint 1: hard-coded)."""
from __future__ import annotations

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

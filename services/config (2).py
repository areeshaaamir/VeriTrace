"""Gateway settings, read from environment variables."""
import os

ORCHESTRATOR_URL = os.getenv("ORCHESTRATOR_URL", "http://localhost:8000")
ORCHESTRATOR_TIMEOUT = float(os.getenv("ORCHESTRATOR_TIMEOUT", 120))

# Tier limits as "<requests>/<seconds>"
TIER_LIMITS = {
    "free": os.getenv("RATE_LIMIT_FREE", "10/60"),
    "standard": os.getenv("RATE_LIMIT_STANDARD", "60/60"),
    "premium": os.getenv("RATE_LIMIT_PREMIUM", "300/60"),
}

# API keys and their tier, as "key:tier,key:tier". Requests without a key use the free tier,
# counted per client IP.
API_KEYS = dict(
    pair.split(":", 1) for pair in os.getenv("GATEWAY_API_KEYS", "demo-standard-key:standard,demo-premium-key:premium").split(",") if ":" in pair
)

# Paths that are never rate limited
EXEMPT_PATHS = {"/api/v1/health", "/docs", "/openapi.json"}

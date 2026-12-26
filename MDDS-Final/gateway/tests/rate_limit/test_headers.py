from app.rate_limit import RateLimitResult, build_rate_limit_headers


def test_allowed_has_no_retry_after():
    h = build_rate_limit_headers(RateLimitResult(True, 5, 4, 0, 60), "free")
    assert h == {"X-RateLimit-Limit": "5", "X-RateLimit-Remaining": "4",
                 "X-RateLimit-Reset": "60", "X-RateLimit-Tier": "free"}


def test_blocked_has_retry_after():
    h = build_rate_limit_headers(RateLimitResult(False, 5, 0, 42, 42), "anonymous")
    assert h["Retry-After"] == "42" and h["X-RateLimit-Remaining"] == "0"

import uuid

URL = "/api/v1/ping"


def hit(client, n, headers=None):
    return [client.get(URL, headers=headers or {}) for _ in range(n)]


def test_anonymous_gets_429_after_limit(client):
    assert [r.status_code for r in hit(client, 4)] == [200, 200, 200, 429]


def test_429_has_retry_headers_and_body(client):
    hit(client, 3)
    r = client.get(URL)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1
    assert r.headers["X-RateLimit-Limit"] == "3"
    assert r.headers["X-RateLimit-Remaining"] == "0"
    assert r.headers["X-RateLimit-Tier"] == "anonymous"
    assert r.json()["detail"] == "Rate limit exceeded"


def test_429_still_carries_request_id(client):
    hit(client, 3)
    rid = str(uuid.uuid4())
    r = client.get(URL, headers={"X-Request-ID": rid})
    assert r.status_code == 429 and r.headers["X-Request-ID"] == rid


def test_success_shows_remaining_quota(client):
    r = client.get(URL)
    assert (r.headers["X-RateLimit-Limit"], r.headers["X-RateLimit-Remaining"]) == ("3", "2")


def test_tiers_have_different_limits(client):
    free = {"X-API-Key": "free-key-123"}
    premium = {"X-API-Key": "premium-key-123"}
    assert all(r.status_code == 200 for r in hit(client, 5, free))
    assert hit(client, 1, free)[0].status_code == 429
    assert all(r.status_code == 200 for r in hit(client, 10, premium))
    assert hit(client, 1, premium)[0].status_code == 429


def test_users_limited_independently(client):
    hit(client, 3)
    r = client.get(URL, headers={"X-API-Key": "free-key-123"})
    assert r.status_code == 200 and r.headers["X-RateLimit-Tier"] == "free"


def test_unknown_key_is_anonymous(client):
    assert client.get(URL, headers={"X-API-Key": "bogus"}).headers["X-RateLimit-Tier"] == "anonymous"


def test_health_is_exempt(client):
    assert all(client.get("/health").status_code == 200 for _ in range(20))


def test_quota_recovers_after_window(client, clock):
    hit(client, 3)
    assert client.get(URL).status_code == 429
    clock.advance(61)
    assert client.get(URL).status_code == 200

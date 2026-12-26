import uuid


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_ping_stub(client):
    r = client.get("/api/v1/ping")
    assert r.json()["message"] == "pong"


def test_health_wins_over_proxy_catch_all(proxy_client):
    assert proxy_client.get("/health").json() == {"status": "ok"}


def test_error_responses_also_carry_id(proxy_client):
    r = proxy_client.get("/api/v1/unknown")
    assert r.status_code == 404
    uuid.UUID(r.headers["X-Request-ID"])

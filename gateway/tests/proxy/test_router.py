import uuid

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from fake_downstream import TEST_ROUTES


def test_downstream_receives_same_id_as_response(proxy_client):
    r = proxy_client.post("/api/v1/image-forensics/analyze")
    assert r.status_code == 200
    assert r.json()["seen_request_id"] == r.headers["X-Request-ID"]


def test_client_valid_id_propagates(proxy_client):
    rid = str(uuid.uuid4())
    r = proxy_client.get("/api/v1/misinfo/check?q=hello", headers={"X-Request-ID": rid})
    assert r.json() == {"q": "hello", "seen_request_id": rid}
    assert r.headers["X-Request-ID"] == rid


def test_invalid_client_id_never_reaches_downstream(proxy_client):
    r = proxy_client.get("/api/v1/misinfo/check", headers={"X-Request-ID": "bad id"})
    seen = r.json()["seen_request_id"]
    assert seen != "bad id" and seen == r.headers["X-Request-ID"]


def test_single_id_header(proxy_client):
    assert len(proxy_client.get("/api/v1/misinfo/check").headers.get_list("x-request-id")) == 1


def test_status_passthrough(proxy_client):
    assert proxy_client.get("/api/v1/misinfo/boom").status_code == 418


def test_other_headers_forwarded(proxy_client):
    r = proxy_client.post("/api/v1/image-forensics/analyze", headers={"X-API-Key": "free-key-123"})
    assert r.json()["x_api_key_seen"] == "free-key-123"


def test_unknown_route_404(proxy_client):
    assert proxy_client.get("/api/v1/nothing").status_code == 404


def _gateway_with(handler, limiter):
    return TestClient(create_app(limiter=limiter, transport=httpx.MockTransport(handler),
                                 routes=TEST_ROUTES))


def test_unreachable_downstream_502(limiter):
    def down(request):
        raise httpx.ConnectError("down")
    r = _gateway_with(down, limiter).get("/api/v1/misinfo/check")
    assert r.status_code == 502
    uuid.UUID(r.headers["X-Request-ID"])


def test_timeout_504(limiter):
    def slow(request):
        raise httpx.ReadTimeout("slow")
    assert _gateway_with(slow, limiter).get("/api/v1/misinfo/check").status_code == 504


def test_proxied_routes_are_rate_limited(proxy_client):
    codes = [proxy_client.get("/api/v1/misinfo/check").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]

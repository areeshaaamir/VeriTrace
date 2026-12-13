"""GW-01: API Gateway — correlation IDs (AC1) and tier-based rate limits (AC2)."""
import json
import logging
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway import app as gw
from gateway.rate_limit import RateLimiter, TierPolicy
from orchestrator import clients, config
from orchestrator.api import app as orchestrator_app
from services import stub_logic
from shared.contracts import ClaimVerificationRequest, ImageForensicsRequest, ProvenanceRequest

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
TEXT = {"text": "Government has announced free laptops for students."}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    gw.limiter.policies = {"free": TierPolicy("free", 3, 60), "standard": TierPolicy("standard", 5, 60),
                           "premium": TierPolicy("premium", 10, 60)}
    gw.limiter.clock = c
    gw.limiter.reset()
    yield c
    gw.limiter.reset()


@pytest.fixture
def client(monkeypatch, clock):
    # The gateway calls the real orchestrator app in-process instead of over the network.
    monkeypatch.setattr(gw, "transport", httpx.ASGITransport(app=orchestrator_app))
    return TestClient(gw.app)


# ======================= AC1: correlation ID =======================
def test_every_request_gets_a_uuid_request_id(client):
    r = client.post("/api/v1/verify", data=TEXT)
    assert r.status_code == 200
    cid = r.headers["X-Request-ID"]
    assert str(uuid.UUID(cid)) == cid
    assert r.json()["correlation_id"] == cid          # the orchestrator saw the same ID


def test_each_request_gets_a_different_id(client):
    ids = {client.post("/api/v1/verify", data=TEXT).headers["X-Request-ID"] for _ in range(3)}
    assert len(ids) == 3


def test_valid_client_id_is_kept(client):
    mine = str(uuid.uuid4())
    r = client.post("/api/v1/verify", data=TEXT, headers={"X-Request-ID": mine})
    assert r.headers["X-Request-ID"] == mine and r.json()["correlation_id"] == mine


def test_invalid_client_id_is_replaced(client):
    r = client.post("/api/v1/verify", data=TEXT, headers={"X-Request-ID": "hello; DROP TABLE"})
    cid = r.headers["X-Request-ID"]
    assert cid != "hello; DROP TABLE" and str(uuid.UUID(cid)) == cid


def test_id_is_propagated_to_all_downstream_services(client, monkeypatch):
    """Gateway -> orchestrator -> image forensics, claim verification, provenance: one ID everywhere."""
    seen = {}
    routes = {"/analyze-image": (ImageForensicsRequest, stub_logic.image_forensics),
              "/verify-claim": (ClaimVerificationRequest, stub_logic.claim_verification),
              "/trace-source": (ProvenanceRequest, stub_logic.provenance_tracing)}

    def handler(request):
        seen[request.url.path] = request.headers.get("X-Request-ID")
        model, fn = routes[request.url.path]
        return httpx.Response(200, json=fn(model.model_validate(json.loads(request.content))).model_dump(mode="json"))

    monkeypatch.setattr(config, "MODE", "http")
    monkeypatch.setattr(clients, "transport", httpx.MockTransport(handler))
    r = client.post("/api/v1/verify", data={"text": "This incident happened in Lahore yesterday."},
                    files={"image": ("protest_lahore.png", PNG, "image/png")})
    cid = r.headers["X-Request-ID"]
    assert r.json()["modality"] == "HYBRID"
    assert seen == {"/analyze-image": cid, "/verify-claim": cid, "/trace-source": cid}


def test_logs_carry_the_request_id(client, caplog):
    with caplog.at_level(logging.INFO, logger="mdds"):
        r = client.post("/api/v1/verify", data=TEXT)
    cid = r.headers["X-Request-ID"]
    ours = [rec for rec in caplog.records if rec.name.startswith("mdds")]
    assert {rec.name for rec in ours} >= {"mdds.gateway", "mdds.orchestrator", "mdds.http"}
    assert all(rec.correlation_id == cid for rec in ours)


# ======================= AC2: tier-based rate limits =======================
def test_free_tier_returns_429_with_retry_headers(client, clock):
    for i in range(3):
        r = client.post("/api/v1/verify", data=TEXT)
        assert r.status_code == 200
        assert r.headers["X-RateLimit-Remaining"] == str(2 - i)
    clock.t += 20
    r = client.post("/api/v1/verify", data=TEXT)
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "40"                   # 60 s window, 20 s already passed
    assert r.headers["X-RateLimit-Limit"] == "3" and r.headers["X-RateLimit-Remaining"] == "0"
    assert r.headers["X-RateLimit-Tier"] == "free"
    assert str(uuid.UUID(r.headers["X-Request-ID"]))           # 429s are traceable too
    assert r.json()["request_id"] == r.headers["X-Request-ID"]


def test_requests_allowed_again_after_the_window(client, clock):
    for _ in range(3):
        client.post("/api/v1/verify", data=TEXT)
    assert client.post("/api/v1/verify", data=TEXT).status_code == 429
    clock.t += 61
    assert client.post("/api/v1/verify", data=TEXT).status_code == 200


def test_tiers_have_different_limits(client):
    std = {"X-API-Key": "demo-standard-key"}
    prem = {"X-API-Key": "demo-premium-key"}
    assert [client.post("/api/v1/verify", data=TEXT, headers=std).status_code for _ in range(6)] == [200] * 5 + [429]
    assert all(client.post("/api/v1/verify", data=TEXT, headers=prem).status_code == 200 for _ in range(10))
    assert client.post("/api/v1/verify", data=TEXT, headers=prem).status_code == 429


def test_blocked_requests_never_reach_the_orchestrator(client, monkeypatch):
    calls = []
    real = gw.forward

    async def counting(*a, **k):
        calls.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(gw, "forward", counting)
    for _ in range(5):
        client.post("/api/v1/verify", data=TEXT)
    assert len(calls) == 3


def test_unknown_api_key_is_rejected(client):
    r = client.post("/api/v1/verify", data=TEXT, headers={"X-API-Key": "stolen"})
    assert r.status_code == 401 and "X-Request-ID" in r.headers


def test_health_is_not_rate_limited(client):
    assert all(client.get("/api/v1/health").status_code == 200 for _ in range(10))


def test_orchestrator_down_returns_503(client, monkeypatch):
    def down(request):
        raise httpx.ConnectError("refused", request=request)
    monkeypatch.setattr(gw, "transport", httpx.MockTransport(down))
    r = client.post("/api/v1/verify", data=TEXT)
    assert r.status_code == 503 and r.json()["request_id"] == r.headers["X-Request-ID"]


def test_rate_limiter_unit():
    t = Clock()
    rl = RateLimiter({"free": TierPolicy("free", 2, 10)}, clock=t)
    assert rl.check("a", "free").allowed and rl.check("a", "free").allowed
    d = rl.check("a", "free")
    assert not d.allowed and d.retry_after == 10
    assert rl.check("b", "free").allowed                      # other clients are counted separately
    t.t += 10
    assert rl.check("a", "free").allowed

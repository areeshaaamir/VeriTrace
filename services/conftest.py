import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.rate_limit import InMemoryRateLimiter
from app.tiers import TierPolicy
from tests.fake_downstream import create_downstream

TEST_ROUTES = {
    "/api/v1/image-forensics": "http://img",
    "/api/v1/misinfo": "http://misinfo",
}


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def small_tiers():
    return {
        "anonymous": TierPolicy(limit=3, window=60),
        "free": TierPolicy(limit=5, window=60),
        "premium": TierPolicy(limit=10, window=60),
        "admin": TierPolicy(limit=20, window=60),
    }


@pytest.fixture
def limiter(small_tiers, clock):
    return InMemoryRateLimiter(tiers=small_tiers, clock=clock)


@pytest.fixture
def client(limiter):
    """Gateway with stub /ping route only (no downstream)."""
    return TestClient(create_app(limiter=limiter))


@pytest.fixture
def proxy_client(limiter):
    """Gateway wired to an in-process fake downstream service."""
    transport = httpx.ASGITransport(app=create_downstream())
    return TestClient(create_app(limiter=limiter, transport=transport, routes=TEST_ROUTES))

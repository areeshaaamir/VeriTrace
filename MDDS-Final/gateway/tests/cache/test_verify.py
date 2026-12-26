"""POST /api/v1/verify with a fake Orchestrator and a fake Redis."""
import base64
import io
import uuid

import fakeredis
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.cache.image_look import describe_image
from app.main import create_app
from app.rate_limit import InMemoryRateLimiter

KEY = {"X-API-Key": "admin-key-123"}
CLAIM = {"text": "Free fuel for 30 days"}


class Gateway:
    def __init__(self, server=None, version="v1", limiter=None):
        self.server = server or fakeredis.FakeServer()
        self.calls = []  # requests that reached the Orchestrator
        self.status = 200
        self.error = None
        self.reply = {"results": {"claim_verification": {"status": "ok"}},
                      "verdict": {"label": "misleading", "confidence": 0.9}}
        self.client = TestClient(create_app(
            limiter=limiter or InMemoryRateLimiter(), transport=httpx.MockTransport(self._orchestrator),
            redis=fakeredis.aioredis.FakeRedis(server=self.server),
            cache_version=version, orchestrator_url="http://orchestrator"))

    def _orchestrator(self, request):
        self.calls.append(request)
        if self.error:
            raise self.error
        return httpx.Response(self.status, json={
            "correlation_id": request.headers["X-Correlation-ID"], **self.reply})

    def verify(self, payload, **headers):
        return self.client.post("/api/v1/verify", json=payload, headers={**KEY, **headers})

    def cache_state(self, payload):
        return self.verify(payload).headers["X-Cache"]

    def redis(self):
        return fakeredis.FakeRedis(server=self.server)


@pytest.fixture
def gw():
    g = Gateway()
    with g.client:
        yield g


def photo():
    grid = np.random.default_rng(4).integers(0, 255, (12, 16, 3), dtype=np.uint8)
    return Image.fromarray(grid).resize((800, 600), Image.Resampling.BICUBIC)


def b64(img, fmt="JPEG", **options):
    buf = io.BytesIO()
    img.save(buf, fmt, **options)
    return base64.b64encode(buf.getvalue()).decode()


# --- Criterion 1: Redis is checked before LangGraph ---

def test_repeated_claim_does_not_call_orchestrator(gw):
    assert gw.cache_state(CLAIM) == "MISS"
    assert gw.cache_state({"text": "FREE fuel  for 30 days!"}) == "HIT"
    assert len(gw.calls) == 1


def test_same_image_file_hits(gw):
    image = {"image_b64": b64(photo())}
    assert [gw.cache_state(image), gw.cache_state(image)] == ["MISS", "HIT"]


def test_recompressed_image_hits_by_64_bit_phash(gw):
    gw.verify({"image_b64": b64(photo(), quality=95)})
    copy = gw.verify({"image_b64": b64(photo(), quality=60)})
    assert (copy.headers["X-Cache"], copy.headers["X-Cache-Match"]) == ("HIT", "similar")
    key = next(k for k in gw.redis().keys() if b":phash:" in k).decode()
    assert len(bytes.fromhex(key.rsplit(":", 1)[1])) * 8 == 64


def test_edited_image_with_same_phash_is_checked_again(gw):
    edited = photo()
    edited.paste(photo().crop((0, 540, 60, 600)), (360, 120))
    a, b = b64(photo(), "PNG"), b64(edited, "PNG")
    assert describe_image(base64.b64decode(a)).phash == describe_image(base64.b64decode(b)).phash
    assert [gw.cache_state({"image_b64": a}), gw.cache_state({"image_b64": b})] == ["MISS", "MISS"]


def test_authentic_verdict_is_not_reused_by_phash(gw):
    gw.reply["verdict"] = {"label": "authentic", "confidence": 0.95}
    gw.verify({"image_b64": b64(photo(), quality=95)})
    assert gw.cache_state({"image_b64": b64(photo(), quality=60)}) == "MISS"


def test_same_image_with_new_caption_misses(gw):
    image = b64(photo())
    gw.verify({"image_b64": image, "text": "Flood in Lahore 2026"})
    assert gw.cache_state({"image_b64": image, "text": "Flood in Karachi 2010"}) == "MISS"


# --- Criterion 2: a hit returns the stored verdict quickly ---

def test_hit_returns_stored_verdict_with_new_request_id(gw):
    old = gw.verify(CLAIM).headers["X-Request-ID"]
    rid = str(uuid.uuid4())
    r = gw.verify(CLAIM, **{"X-Request-ID": rid})
    assert r.json()["verdict"] == gw.reply["verdict"]
    assert r.json()["correlation_id"] == r.headers["X-Request-ID"] == rid
    assert old not in r.text
    assert float(r.headers["X-Cache-Time-Ms"]) < 100


@pytest.mark.parametrize("verdict,ttl", [({"label": "false", "confidence": 0.9}, 86400),
                                         ({"label": "false", "confidence": 0.4}, 3600), (None, 3600)])
def test_expiry_depends_on_confidence(gw, verdict, ttl):
    gw.reply["verdict"] = verdict
    gw.verify(CLAIM)
    assert ttl - 5 <= gw.redis().ttl(gw.redis().keys()[0]) <= ttl


# --- Safety ---

def test_orchestrator_gets_the_gateway_id_in_both_headers(gw):
    rid = gw.verify(CLAIM).headers["X-Request-ID"]
    assert gw.calls[0].headers["X-Request-ID"] == gw.calls[0].headers["X-Correlation-ID"] == rid


def test_failed_results_are_not_stored(gw):
    gw.reply["results"] = {"claim_verification": {"status": "error"}}
    gw.verify(CLAIM)
    gw.status = 422
    assert gw.verify({"text": "another"}).status_code == 422
    assert gw.redis().keys() == []


def test_new_cache_version_ignores_old_verdicts(gw):
    gw.verify(CLAIM)
    new = Gateway(server=gw.server, version="v2")
    with new.client:
        assert new.cache_state(CLAIM) == "MISS"


def test_redis_down_still_verifies(gw):
    gw.server.connected = False
    r = gw.verify(CLAIM)
    assert (r.status_code, r.headers["X-Cache"]) == (200, "MISS")


@pytest.mark.parametrize("error,status", [(httpx.ConnectError("x"), 502), (httpx.ReadTimeout("x"), 504)])
def test_orchestrator_down(gw, error, status):
    gw.error = error
    assert gw.verify(CLAIM).status_code == status


def test_bad_json_is_rejected(gw):
    assert gw.client.post("/api/v1/verify", content="{", headers=KEY).status_code == 422


def test_cache_hits_still_count_toward_rate_limit(limiter):  # anonymous limit is 3 in tests
    g = Gateway(limiter=limiter)
    with g.client:
        codes = [g.client.post("/api/v1/verify", json=CLAIM).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_broken_redis_entry_is_ignored(gw):
    gw.verify(CLAIM)
    gw.redis().set(gw.redis().keys()[0], "{broken")
    assert gw.cache_state(CLAIM) == "MISS"
    assert gw.cache_state(CLAIM) == "HIT"  # the broken entry was replaced


def test_blank_images_do_not_share_a_verdict(gw):
    red, blue = (b64(Image.new("RGB", (300, 300), c), "PNG") for c in ("red", "blue"))
    assert [gw.cache_state({"image_b64": red}), gw.cache_state({"image_b64": blue})] == ["MISS", "MISS"]


def test_keys_do_not_contain_the_users_text(gw):
    gw.verify(CLAIM)
    assert b"fuel" not in gw.redis().keys()[0]


def test_sideways_phone_photo_matches_its_upright_copy(gw):
    tag = Image.Exif()
    tag[0x0112] = 8  # "rotate me" tag: the pixels are stored sideways
    sideways = photo().transpose(Image.Transpose.ROTATE_270)
    gw.verify({"image_b64": b64(sideways, quality=95, exif=tag)})
    assert gw.verify({"image_b64": b64(photo(), quality=80)}).headers["X-Cache-Match"] == "similar"


def test_resized_copy_matches(gw):
    gw.verify({"image_b64": b64(photo(), quality=95)})
    assert gw.cache_state({"image_b64": b64(photo().resize((560, 420)), quality=75)}) == "HIT"


def test_text_with_a_broken_character_422(gw):
    response = gw.client.post("/api/v1/verify", content='{"text": "bad \\ud800 text"}',
                              headers={**KEY, "Content-Type": "application/json"})
    assert response.status_code == 422
    assert gw.calls == []

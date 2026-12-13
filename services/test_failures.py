"""OR-03: service calls over HTTP with timeouts, one retry and graceful failure."""
import json

import httpx
import pytest

from orchestrator import clients, config
from orchestrator.graph import graph
from services import stub_logic
from shared.contracts import ClaimVerificationRequest, ImageForensicsRequest, ProvenanceRequest

ROUTES = {"/analyze-image": (ImageForensicsRequest, stub_logic.image_forensics),
          "/verify-claim": (ClaimVerificationRequest, stub_logic.claim_verification),
          "/trace-source": (ProvenanceRequest, stub_logic.provenance_tracing)}


def make_transport(overrides=None, calls=None):
    """Fake network: answers like the stub services unless a path is overridden."""
    overrides = overrides or {}

    def handler(request: httpx.Request):
        path = request.url.path
        if calls is not None:
            calls[path] = calls.get(path, 0) + 1
        if path in overrides:
            return overrides[path](request)
        model, fn = ROUTES[path]
        return httpx.Response(200, json=fn(model.model_validate(json.loads(request.content))).model_dump(mode="json"))
    return httpx.MockTransport(handler)


@pytest.fixture
def http_mode(monkeypatch):
    monkeypatch.setattr(config, "MODE", "http")
    monkeypatch.setattr(config, "SERVICE_RETRIES", 1)


def test_http_mode_happy_path(http_mode, monkeypatch):
    calls = {}
    monkeypatch.setattr(clients, "transport", make_transport(calls=calls))
    r = graph.invoke({"text": "This happened in Lahore yesterday.", "image": "protest.jpg"})
    assert r["final"]["overall_verdict"] == "Misleading - old image, false context"
    assert calls == {"/analyze-image": 1, "/verify-claim": 1, "/trace-source": 1}


def test_server_error_is_retried_once_then_marked_unavailable(http_mode, monkeypatch):
    calls = {}
    monkeypatch.setattr(clients, "transport", make_transport({"/analyze-image": lambda r: httpx.Response(500)}, calls))
    r = graph.invoke({"text": "This happened in Lahore yesterday.", "image": "protest.jpg"})
    assert calls["/analyze-image"] == 2                      # first try + one retry
    assert r["image_result"]["status"] == "unavailable"
    assert r["claim_result"]["status"] == "completed"        # the rest of the job still runs
    assert r["final"]["needs_review"] is True
    assert "image forensics" in r["final"]["summary"]


def test_timeout_is_reported(http_mode, monkeypatch):
    def slow(request):
        raise httpx.ReadTimeout("timed out", request=request)
    monkeypatch.setattr(clients, "transport", make_transport({"/verify-claim": slow}))
    r = graph.invoke({"text": "Government announced free laptops.", "image": None})
    assert r["claim_result"]["status"] == "unavailable"
    assert "timed out" in r["claim_result"]["explanation"]
    assert r["provenance_result"]["status"] == "completed"


def test_client_error_is_not_retried(http_mode, monkeypatch):
    calls = {}
    monkeypatch.setattr(clients, "transport", make_transport({"/trace-source": lambda r: httpx.Response(422)}, calls))
    r = graph.invoke({"text": "Government announced free laptops.", "image": None})
    assert calls["/trace-source"] == 1
    assert r["provenance_result"]["status"] == "unavailable"


def test_response_that_breaks_the_contract_is_rejected(http_mode, monkeypatch):
    bad = lambda r: httpx.Response(200, json={"verdict": "definitely fake", "confidence": 7})
    monkeypatch.setattr(clients, "transport", make_transport({"/analyze-image": bad}))
    r = graph.invoke({"text": "", "image": "x.jpg"})
    assert r["image_result"]["status"] == "unavailable"
    assert "contract" in r["image_result"]["explanation"]


def test_service_down(http_mode, monkeypatch):
    def down(request):
        raise httpx.ConnectError("refused", request=request)
    monkeypatch.setattr(clients, "transport", make_transport({"/trace-source": down}))
    r = graph.invoke({"text": "", "image": "x.jpg"})
    assert r["provenance_result"]["status"] == "unavailable"
    assert r["final"]["needs_review"] is True

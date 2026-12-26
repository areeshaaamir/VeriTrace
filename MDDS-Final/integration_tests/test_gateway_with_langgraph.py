"""The real gateway talking to the real LangGraph Orchestrator (fake AI services and Redis)."""
import socket
import sys
import threading
from pathlib import Path

import fakeredis
import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

sys.dont_write_bytecode = True  # no __pycache__ folders
sys.path.insert(0, str(Path(__file__).parents[1] / "gateway"))

from app.main import create_app as create_gateway  # noqa: E402
from orchestrator.app import create_app as create_orchestrator  # noqa: E402
from orchestrator.tests.helpers import Recorder, image_b64, make_orchestrator  # noqa: E402

TEXT_CHECKS = ["claim_verification", "provenance_tracing"]


@pytest.fixture
def system():
    ai = Recorder()
    orchestrator = create_orchestrator(make_orchestrator(ai))
    gateway = create_gateway(transport=httpx.ASGITransport(app=orchestrator),
                             redis=fakeredis.aioredis.FakeRedis(), orchestrator_url="http://orchestrator")
    with TestClient(gateway, headers={"X-API-Key": "admin-key-123"}) as client:
        yield client, ai


@pytest.mark.parametrize("payload,expected", [
    ({"text": "Free fuel for 30 days"}, TEXT_CHECKS),
    ({"image_b64": image_b64()}, ["image_forensics", "provenance_tracing"]),
    ({"text": "Flood in Lahore", "image_b64": image_b64()}, ["image_forensics", *TEXT_CHECKS]),
])
def test_ai_services_run_once_then_the_cache_answers(system, payload, expected):
    client, ai = system
    first = client.post("/api/v1/verify", json=payload)
    second = client.post("/api/v1/verify", json=payload)
    assert (first.headers["X-Cache"], second.headers["X-Cache"]) == ("MISS", "HIT")
    assert sorted(ai.services()) == sorted(expected)  # each service ran once, not twice
    assert second.json()["results"].keys() == first.json()["results"].keys()


def test_one_request_id_reaches_every_ai_service(system):
    client, ai = system
    response = client.post("/api/v1/verify", json={"text": "claim"})
    assert {call["correlation_id"] for call in ai.calls} == {response.headers["X-Request-ID"]}


@pytest.mark.parametrize("payload", [{}, {"text": "  "}, {"image_b64": "bm90IGFuIGltYWdl"}])
def test_invalid_payloads_are_rejected_and_not_saved(system, payload):
    client, ai = system
    for _ in range(2):
        response = client.post("/api/v1/verify", json=payload)
        assert (response.status_code, response.headers["X-Cache"]) == (422, "MISS")
    assert ai.calls == []


def test_real_services_are_connected_by_their_address(monkeypatch):
    """Three AI services running on a real port, like the ones the team will add."""
    received = {}
    services = FastAPI()

    @services.post("/{name}")
    async def service(name: str, request: Request):
        received[name] = (await request.json(), request.headers["X-Correlation-ID"])
        return {"status": "ok", "from": name, **({"ocr_text": "FREE FUEL"} if name == "image_forensics" else {})}

    with socket.create_server(("127.0.0.1", 0)) as port:
        server = uvicorn.Server(uvicorn.Config(services, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [port]})
        thread.start()
        for name in ("image_forensics", *TEXT_CHECKS):
            monkeypatch.setenv(f"{name.upper()}_URL", f"http://127.0.0.1:{port.getsockname()[1]}/{name}")
        gateway = create_gateway(transport=httpx.ASGITransport(app=create_orchestrator()),
                                 redis=fakeredis.aioredis.FakeRedis(), orchestrator_url="http://orchestrator")
        try:
            with TestClient(gateway, headers={"X-API-Key": "admin-key-123"}) as client:
                response = client.post("/api/v1/verify", json={"text": "Is this true?", "image_b64": image_b64()})
        finally:
            server.should_exit = True
            thread.join()

    body = response.json()
    assert body["status"] == "complete"
    assert {name: result["from"] for name, result in body["results"].items()} == {n: n for n in received}
    assert received["claim_verification"][0]["text"] == "Is this true?\nFREE FUEL"
    assert {request_id for _, request_id in received.values()} == {response.headers["X-Request-ID"]}

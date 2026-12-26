"""Per-service timeouts and partial results, through the real gateway and LangGraph."""
import asyncio
import sys
import time
from pathlib import Path

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient

sys.dont_write_bytecode = True  # no __pycache__ folders
sys.path.insert(0, str(Path(__file__).parents[1] / "gateway"))

from app.main import create_app as create_gateway  # noqa: E402
from orchestrator.app import create_app as create_orchestrator  # noqa: E402
from orchestrator.graph import Orchestrator  # noqa: E402
from orchestrator.nodes import (  # noqa: E402
    ClaimVerificationNode, ImageForensicsNode, ProvenanceTracingNode, http_service, timeout_for)
from orchestrator.tests.helpers import image_b64  # noqa: E402

FORENSICS, NLI, PROVENANCE = "image_forensics", "claim_verification", "provenance_tracing"
NODES = {FORENSICS: ImageForensicsNode, NLI: ClaimVerificationNode, PROVENANCE: ProvenanceTracingNode}
ANSWERS = {FORENSICS: {"status": "ok", "label": "manipulated"},
           NLI: {"status": "ok", "stance": "refutes"},
           PROVENANCE: {"status": "ok", "source": "found"}}
TEXT = {"text": "Flood in Lahore"}
HYBRID = {**TEXT, "image_b64": image_b64()}
LIMIT = 0.3  # seconds, short so that the tests are quick
STALL = 30


class System:
    """Gateway + LangGraph with fake AI services that can be made slow or broken."""

    def __init__(self):
        self.slow, self.broken, self.cancelled = set(), {}, []
        graph = Orchestrator(**{name: node(self.service(name), timeout=LIMIT) for name, node in NODES.items()})
        self.client = TestClient(create_gateway(
            transport=httpx.ASGITransport(app=create_orchestrator(graph)),
            redis=fakeredis.aioredis.FakeRedis(), orchestrator_url="http://orchestrator"),
            headers={"X-API-Key": "admin-key-123"})

    def service(self, name):
        async def call(payload, correlation_id):
            try:
                await asyncio.sleep(STALL if name in self.slow else 0)
            except asyncio.CancelledError:
                self.cancelled.append(name)
                raise
            if name in self.broken:
                raise self.broken[name]
            return ANSWERS[name]
        return call

    def verify(self, payload):
        began = time.perf_counter()
        response = self.client.post("/api/v1/verify", json=payload)
        assert time.perf_counter() - began < 3, "the request was held up"
        return response


@pytest.fixture
def system():
    s = System()
    with s.client:
        yield s


def test_scenario_1_all_services_complete(system):
    body = system.verify(HYBRID).json()
    assert body["results"] == ANSWERS
    assert (body["status"], body["notice"], body["timed_out"], body["failed"]) == ("complete", None, [], [])


def test_scenario_2_provenance_timeout_is_handled_and_the_call_is_cancelled(system):
    system.slow = {PROVENANCE}
    response = system.verify(HYBRID)
    assert response.status_code == 200
    assert response.json()["results"][PROVENANCE] == {"status": "timeout", "limit_seconds": LIMIT}
    assert system.cancelled == [PROVENANCE]


def test_scenario_3_forensics_and_nli_return_when_provenance_times_out(system):
    system.slow = {PROVENANCE}
    results = system.verify(HYBRID).json()["results"]
    assert results[FORENSICS] == ANSWERS[FORENSICS]
    assert results[NLI] == ANSWERS[NLI]


@pytest.mark.parametrize("slow", [FORENSICS, NLI])
def test_scenario_4_another_service_times_out_and_the_rest_still_run(system, slow):
    system.slow = {slow}
    body = system.verify(HYBRID).json()
    assert {n: r for n, r in body["results"].items() if n != slow} == {n: r for n, r in ANSWERS.items() if n != slow}
    assert (body["status"], body["timed_out"]) == ("partial", [slow])
    assert "do not treat this as a final verdict" in body["notice"]


def test_scenario_5_two_services_time_out(system):
    system.slow = {FORENSICS, PROVENANCE}
    body = system.verify(HYBRID).json()
    assert body["results"][NLI] == ANSWERS[NLI]
    assert (body["status"], body["timed_out"]) == ("partial", [FORENSICS, PROVENANCE])


def test_scenario_5_every_service_times_out(system):
    system.slow = set(NODES)
    response = system.verify(HYBRID)
    assert (response.status_code, response.json()["status"]) == (504, "failed")
    assert response.json()["timed_out"] == [FORENSICS, NLI, PROVENANCE]


def test_scenario_6_the_response_says_it_is_partial_and_why(system):
    system.slow = {PROVENANCE}
    body = system.verify(HYBRID).json()
    assert (body["status"], body["timed_out"], body["failed"], body["skipped"]) == ("partial", [PROVENANCE], [], [])
    assert body["notice"] == ("Partial result: Provenance Tracing timed out. "
                              "Showing results from Visual Forensics, Claim Verification (NLI stance).")


def test_a_failure_is_reported_separately_from_a_timeout(system):
    system.slow, system.broken = {PROVENANCE}, {FORENSICS: httpx.ConnectError("secret-host is down")}
    response = system.verify(HYBRID)
    body = response.json()
    assert (body["status"], body["timed_out"], body["failed"]) == ("partial", [PROVENANCE], [FORENSICS])
    assert body["results"][NLI] == ANSWERS[NLI]
    assert "secret-host" not in response.text


@pytest.mark.parametrize("bad", [None, ["list"], {"confidence": float("nan")}, {"text": "\ud800"}],
                         ids=["nothing", "list", "NaN", "broken-text"])
def test_an_invalid_service_answer_counts_as_a_failure(system, monkeypatch, bad):
    monkeypatch.setitem(ANSWERS, PROVENANCE, bad)
    body = system.verify(TEXT).json()
    assert (body["status"], body["failed"]) == ("partial", [PROVENANCE])
    assert body["results"][NLI] == ANSWERS[NLI]


def test_a_timeout_from_the_http_client_counts_as_a_timeout(system):
    system.broken = {PROVENANCE: httpx.ReadTimeout("slow")}
    assert system.verify(TEXT).json()["timed_out"] == [PROVENANCE]


def test_partial_results_are_not_saved_in_the_verdict_cache(system):
    system.slow = {PROVENANCE}
    system.verify(TEXT)
    system.slow = set()
    assert [system.verify(TEXT).headers["X-Cache"] for _ in range(2)] == ["MISS", "HIT"]


async def test_a_real_silent_service_is_disconnected():
    """A network service that accepts the request and never answers."""
    disconnected = asyncio.Event()

    async def silent(reader, writer):
        await reader.read()  # returns when the orchestrator closes the connection
        disconnected.set()
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/trace"
    body = await Orchestrator(provenance_tracing=ProvenanceTracingNode(http_service(url), timeout=LIMIT)).run(TEXT, "id")
    await asyncio.wait_for(disconnected.wait(), 2)
    server.close()
    assert (body["status"], body["timed_out"]) == ("partial", [PROVENANCE])


async def test_a_shared_http_client_works_for_every_request():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": 1}))) as c:
        call = http_service("http://service", c)
        assert [await call({}, "1"), await call({}, "2")] == [{"ok": 1}, {"ok": 1}]


def test_each_service_has_its_own_configurable_limit(monkeypatch):
    monkeypatch.setenv("PROVENANCE_TRACING_TIMEOUT_SECONDS", "2.5")
    assert [node().timeout for node in NODES.values()] == [20, 15, 2.5]


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_an_invalid_limit_is_refused(monkeypatch, value):
    monkeypatch.setenv("PROVENANCE_TRACING_TIMEOUT_SECONDS", value)
    with pytest.raises(ValueError):
        timeout_for(PROVENANCE)

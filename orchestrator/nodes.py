"""Service nodes. Sprint 1 uses stubs; real services plug in through `call`.

`http_service` shows how a real downstream FastAPI service is called with the
same X-Correlation-ID header.
"""
import logging
from typing import Awaitable, Callable

import httpx

from .correlation import HEADER, reset_id, set_id

from .state import (
    ALL_SERVICES,
    CLAIM_VERIFICATION,
    IMAGE_FORENSICS,
    PROVENANCE_TRACING,
    OrchestratorState,
)

log = logging.getLogger("orchestrator.nodes")

ServiceCall = Callable[[dict, str], Awaitable[dict]]


class ServiceNode:
    name = "service"

    def __init__(self, call: ServiceCall | None = None):
        self.call = call or self.stub

    async def __call__(self, state: OrchestratorState) -> dict:
        token = set_id(state["correlation_id"])
        try:
            log.info("%s started", self.name)
            result = await self.call(state["payload"], state["correlation_id"])
            log.info("%s finished", self.name)
        finally:
            reset_id(token)
        return {"results": {self.name: result}, "trace": [self.name]}

    async def stub(self, payload: dict, correlation_id: str) -> dict:
        return {"status": "stub", "service": self.name, "correlation_id": correlation_id}


class ImageForensicsNode(ServiceNode):
    name = IMAGE_FORENSICS


class ClaimVerificationNode(ServiceNode):
    name = CLAIM_VERIFICATION


class ProvenanceTracingNode(ServiceNode):
    name = PROVENANCE_TRACING


class ResultAggregator:
    async def __call__(self, state: OrchestratorState) -> dict:
        ran = state.get("results", {})
        skipped = [name for name in ALL_SERVICES if name not in ran]
        log.info("aggregated %d results, skipped %s", len(ran), skipped or "none")
        return {"skipped": skipped, "trace": ["aggregate"]}


def http_service(url: str, client: httpx.AsyncClient | None = None) -> ServiceCall:
    """Call a real service, passing the correlation ID on."""

    async def call(payload: dict, correlation_id: str) -> dict:
        async with (client or httpx.AsyncClient(timeout=30)) as http:
            resp = await http.post(url, json=payload, headers={HEADER: correlation_id})
            resp.raise_for_status()
            return resp.json()

    return call

"""Service nodes. A service is a stub until its address is set, for example
IMAGE_FORENSICS_URL=http://localhost:8002/analyze

`http_service` shows how a real downstream FastAPI service is called with the
same X-Correlation-ID header.

Every service has its own time limit. A service that is too slow or fails gives a
"timeout" or "error" result, so the other services still finish and return theirs.

Image Forensics returns the text it read with Tesseract as "ocr_text":
    {"status": "ok", "ocr_text": "FREE FUEL FOR 30 DAYS"}    (null or "" when there is none)
"""
import asyncio
import json
import logging
import os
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

# Seconds each service may take. Change one with an environment variable, for example
# PROVENANCE_TRACING_TIMEOUT_SECONDS=5. Keep image_forensics + the slower of the other
# two below the gateway's 60 seconds.
DEFAULT_TIMEOUTS = {IMAGE_FORENSICS: 20, CLAIM_VERIFICATION: 15, PROVENANCE_TRACING: 8}
NON_CRITICAL = {PROVENANCE_TRACING}  # the result is still useful without these
USER_INPUT, OCR = "user_input", "ocr"  # where a piece of text came from
LABELS = {
    IMAGE_FORENSICS: "Visual Forensics",
    CLAIM_VERIFICATION: "Claim Verification (NLI stance)",
    PROVENANCE_TRACING: "Provenance Tracing",
}


def timeout_for(service: str) -> float:
    variable = f"{service.upper()}_TIMEOUT_SECONDS"
    seconds = float(os.getenv(variable, DEFAULT_TIMEOUTS[service]))
    if not 0 < seconds < float("inf"):
        raise ValueError(f"{variable} must be more than 0")
    return seconds


class ServiceNode:
    name = "service"

    def __init__(self, call: ServiceCall | None = None, timeout: float | None = None):
        url = os.getenv(f"{self.name.upper()}_URL")
        self.call = call or (http_service(url) if url else self.stub)
        self.timeout = timeout or timeout_for(self.name)

    async def __call__(self, state: OrchestratorState) -> dict:
        token = set_id(state["correlation_id"])
        try:
            log.info("%s started", self.name)
            async with asyncio.timeout(self.timeout):  # cancels the call at the limit
                result = await self.call(self.payload_for(state), state["correlation_id"])
            self.check(result)
            log.info("%s finished", self.name)
        except (TimeoutError, httpx.TimeoutException):
            log.warning("%s timed out (limit %g s)", self.name, self.timeout)
            result = {"status": "timeout", "limit_seconds": self.timeout}
        except Exception:
            log.exception("%s failed", self.name)
            result = {"status": "error"}
        finally:
            reset_id(token)
        return {"results": {self.name: result}, "trace": [self.name]}

    @staticmethod
    def check(result) -> None:
        """One bad answer must not spoil the whole response."""
        if not isinstance(result, dict):
            raise ValueError("the service must return a JSON object")
        json.dumps(result, allow_nan=False, ensure_ascii=False).encode()  # refuses NaN and broken text

    def payload_for(self, state: OrchestratorState) -> dict:
        return state["payload"]

    async def stub(self, payload: dict, correlation_id: str) -> dict:
        return {"status": "stub", "service": self.name, "correlation_id": correlation_id}


class ImageForensicsNode(ServiceNode):
    name = IMAGE_FORENSICS


class ClaimVerificationNode(ServiceNode):
    name = CLAIM_VERIFICATION

    def payload_for(self, state: OrchestratorState) -> dict:
        """The usual payload, but "text" also holds the OCR text, plus the source of each part."""
        return {**state["payload"], "text": state["claim_text"], "text_segments": state["text_segments"]}


class ProvenanceTracingNode(ServiceNode):
    name = PROVENANCE_TRACING


class TextConsolidator:
    """Merge the user's text and the OCR text before Claim Verification (NLI) runs."""

    async def __call__(self, state: OrchestratorState) -> dict:
        forensics = state.get("results", {}).get(IMAGE_FORENSICS)
        ocr_text = forensics.get("ocr_text") if isinstance(forensics, dict) else None
        found = ((USER_INPUT, state["payload"].get("text")), (OCR, ocr_text))
        segments = [{"source": source, "text": text.strip()} for source, text in found
                    if isinstance(text, str) and text.strip()]
        log.info("text consolidated from: %s", ", ".join(s["source"] for s in segments) or "nothing")
        return {
            "text_segments": segments,
            "claim_text": "\n".join(s["text"] for s in segments),
            "trace": ["consolidate_text"],
        }


class ResultAggregator:
    async def __call__(self, state: OrchestratorState) -> dict:
        ran = state.get("results", {})
        skipped = [name for name in ALL_SERVICES if name not in ran]
        log.info("aggregated %d results, skipped %s", len(ran), skipped or "none")
        return {"skipped": skipped, "trace": ["aggregate"], "summary": self.summarise(ran)}

    @staticmethod
    def summarise(ran: dict) -> dict:
        """Say whether the answer is complete and, if not, tell the user what is missing."""
        def having(*statuses):
            return [name for name in ALL_SERVICES
                    if isinstance(ran.get(name), dict) and ran[name].get("status") in statuses]

        def names(services):
            return ", ".join(LABELS[name] for name in services)

        timed_out, failed = having("timeout"), having("error", "failed")
        missing = timed_out + failed
        done = [name for name in ALL_SERVICES if name in ran and name not in missing]
        if not missing:
            return {"status": "complete", "notice": None, "timed_out": [], "failed": []}

        reasons = [f"{names(timed_out)} timed out"] if timed_out else []
        reasons += [f"{names(failed)} failed"] if failed else []
        reason = " and ".join(reasons)
        if not done:
            status, notice = "failed", f"No results: {reason}. Please try again."
        else:
            status, notice = "partial", f"Partial result: {reason}. Showing results from {names(done)}."
            if set(missing) - NON_CRITICAL:
                notice += " An important check is missing, so do not treat this as a final verdict."
        return {"status": status, "notice": notice, "timed_out": timed_out, "failed": failed}


def http_service(url: str, client: httpx.AsyncClient | None = None) -> ServiceCall:
    """Call a real service, passing the correlation ID on. ServiceNode sets the time limit."""

    async def call(payload: dict, correlation_id: str) -> dict:
        if client:  # shared client: its owner closes it
            return await send(client, payload, correlation_id)
        async with httpx.AsyncClient(timeout=None) as http:
            return await send(http, payload, correlation_id)

    async def send(http: httpx.AsyncClient, payload: dict, correlation_id: str) -> dict:
        resp = await http.post(url, json=payload, headers={HEADER: correlation_id})
        resp.raise_for_status()
        return resp.json()

    return call

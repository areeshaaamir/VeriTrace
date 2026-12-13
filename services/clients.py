"""Calls the three AI services, over HTTP or in-process (OR-03: timeouts, retry, graceful failure)."""
import time

import httpx
import logging

from pydantic import BaseModel, ValidationError

from services import stub_logic
from shared import correlation
from shared.contracts import (ClaimVerificationRequest, ClaimVerificationResponse, ImageForensicsRequest,
                              ImageForensicsResponse, ProvenanceRequest, ProvenanceResponse)

from . import config

log = logging.getLogger("mdds.orchestrator")

# Tests can set this to an httpx.MockTransport to simulate slow or broken services.
transport = None

SERVICES = {
    "image_forensics": (lambda: config.IMAGE_FORENSICS_URL, "/analyze-image", ImageForensicsResponse, stub_logic.image_forensics),
    "claim_verification": (lambda: config.CLAIM_VERIFICATION_URL, "/verify-claim", ClaimVerificationResponse, stub_logic.claim_verification),
    "provenance_tracing": (lambda: config.PROVENANCE_URL, "/trace-source", ProvenanceResponse, stub_logic.provenance_tracing),
}


def unavailable(service: str, reason: str) -> dict:
    return {"service": service, "status": "unavailable", "confidence": 0.0,
            "explanation": f"{service.replace('_', ' ').title()} was unavailable: {reason}"}


def call(service: str, request: BaseModel, cid: str | None = None) -> dict:
    """Returns the service response as a dict. Never raises: failures become an 'unavailable' result."""
    base, path, response_model, local_fn = SERVICES[service]
    if config.MODE == "local":
        return local_fn(request).model_dump()

    attempts = 1 + max(0, config.SERVICE_RETRIES)
    last_error = "unknown error"
    for attempt in range(attempts):
        try:
            with httpx.Client(transport=transport, timeout=config.SERVICE_TIMEOUT) as client:
                r = client.post(base() + path, json=request.model_dump(mode="json"),
                                headers=correlation.outgoing_headers(cid))
            if r.status_code >= 500:
                last_error = f"HTTP {r.status_code}"
            elif r.status_code >= 400:
                return unavailable(service, f"rejected the request (HTTP {r.status_code})")  # retrying won't help
            else:
                return response_model.model_validate(r.json()).model_dump()
        except httpx.TimeoutException:
            last_error = f"timed out after {config.SERVICE_TIMEOUT:g}s"
        except httpx.TransportError as e:
            last_error = f"connection failed ({type(e).__name__})"
        except (ValidationError, ValueError):
            return unavailable(service, "returned a response that does not match the contract")
        with correlation.use(cid):
            log.warning("%s attempt %d failed: %s", service, attempt + 1, last_error)
        if attempt < attempts - 1:
            time.sleep(0.2)
    return unavailable(service, f"{last_error} after {attempts} attempt(s)")


def image_forensics(job_id: str, image_ref: str, cid: str | None = None) -> dict:
    return call("image_forensics", ImageForensicsRequest(job_id=job_id, image_ref=image_ref), cid)


def claim_verification(job_id: str, text: str, forensics: dict | None, cid: str | None = None) -> dict:
    f = ImageForensicsResponse.model_validate(forensics) if forensics and forensics.get("status") == "completed" else None
    return call("claim_verification", ClaimVerificationRequest(job_id=job_id, claim_text=text, image_forensics=f), cid)


def provenance_tracing(job_id: str, text: str | None, image_ref: str | None, cid: str | None = None) -> dict:
    return call("provenance_tracing", ProvenanceRequest(job_id=job_id, text=text or None, image_ref=image_ref or None), cid)

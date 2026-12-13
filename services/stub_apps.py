"""FastAPI stub apps for the three AI services.

Run each one on its own port, for example:
    uvicorn services.stub_apps:image_forensics_app --port 8001
    uvicorn services.stub_apps:claim_verification_app --port 8002
    uvicorn services.stub_apps:provenance_app --port 8003
"""
import logging

from fastapi import FastAPI

from services import stub_logic
from shared import correlation
from shared.contracts import (ClaimVerificationRequest, ClaimVerificationResponse, ImageForensicsRequest,
                              ImageForensicsResponse, ProvenanceRequest, ProvenanceResponse)


# Each stub is started in its own process; SERVICE_NAME sets the name used in its logs.
import os
correlation.setup_logging(os.getenv("SERVICE_NAME", "ai-service"))
log = logging.getLogger("mdds.service")


def _health(app: FastAPI, name: str):
    @app.get("/health")
    def health():
        return {"service": name, "status": "ok", "stub": True}


image_forensics_app = FastAPI(title="Image Forensics (stub)")
image_forensics_app.add_middleware(correlation.CorrelationIdMiddleware)
_health(image_forensics_app, "image_forensics")


@image_forensics_app.post("/analyze-image", response_model=ImageForensicsResponse)
def analyze_image(req: ImageForensicsRequest):
    log.info("analyzing image %s for %s", req.image_ref, req.job_id)
    return stub_logic.image_forensics(req)


claim_verification_app = FastAPI(title="Claim Verification (stub)")
claim_verification_app.add_middleware(correlation.CorrelationIdMiddleware)
_health(claim_verification_app, "claim_verification")


@claim_verification_app.post("/verify-claim", response_model=ClaimVerificationResponse)
def verify_claim(req: ClaimVerificationRequest):
    log.info("verifying claim for %s", req.job_id)
    return stub_logic.claim_verification(req)


provenance_app = FastAPI(title="Provenance Tracing (stub)")
provenance_app.add_middleware(correlation.CorrelationIdMiddleware)
_health(provenance_app, "provenance_tracing")


@provenance_app.post("/trace-source", response_model=ProvenanceResponse)
def trace_source(req: ProvenanceRequest):
    log.info("tracing provenance for %s", req.job_id)
    return stub_logic.provenance_tracing(req)

"""Request/response contracts shared by the orchestrator and the three AI services (task S1-8).

Every service:
  * accepts a JSON request with a `job_id`,
  * returns a JSON response with `service`, `status`, `verdict`, `confidence` (0-1) and `explanation`,
  * exposes GET /health.
Images are passed as a reference (`image_ref`: S3 URI, URL or local path), never as raw bytes,
so large files do not travel between services.

These are DRAFT contracts: confirm the fields with each service owner before integration.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Modality = Literal["TEXT_ONLY", "IMAGE_ONLY", "HYBRID", "INVALID"]


class ServiceResult(BaseModel):
    """Fields every service response has."""
    service: str
    status: Literal["completed", "unavailable"] = "completed"
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    explanation: str = ""


# ----------------------------------------------------------------- Image Forensics
class ImageForensicsRequest(BaseModel):
    job_id: str
    image_ref: str


class Region(BaseModel):
    x: int
    y: int
    width: int
    height: int
    score: float = Field(ge=0.0, le=1.0)


class ImageForensicsResponse(ServiceResult):
    service: str = "image_forensics"
    verdict: Literal["authentic", "ai_generated", "manipulated", "inconclusive"] = "inconclusive"
    ai_generated_prob: float = Field(0.0, ge=0.0, le=1.0)
    manipulation_score: float = Field(0.0, ge=0.0, le=1.0)
    suspicious_regions: list[Region] = []
    faces_checked: int = 0
    exif: dict[str, str] = {}


# ----------------------------------------------------------------- Claim Verification
class ClaimVerificationRequest(BaseModel):
    job_id: str
    claim_text: str
    language: Optional[str] = None
    # Hybrid payloads: the forensics result is passed on in case the service wants to use it.
    image_forensics: Optional[ImageForensicsResponse] = None


class Evidence(BaseModel):
    title: str
    url: str
    source: str
    published_at: Optional[str] = None
    stance: Literal["supports", "refutes", "neutral"] = "neutral"


class ClaimVerificationResponse(ServiceResult):
    service: str = "claim_verification"
    verdict: Literal["supported", "refuted", "missing_context", "unverified"] = "unverified"
    claim: str = ""
    evidence: list[Evidence] = []


# ----------------------------------------------------------------- Provenance Tracing
class ProvenanceRequest(BaseModel):
    job_id: str
    text: Optional[str] = None
    image_ref: Optional[str] = None


class Appearance(BaseModel):
    url: str
    first_seen: Optional[str] = None
    title: str = ""


class ProvenanceResponse(ServiceResult):
    service: str = "provenance_tracing"
    verdict: Literal["original", "reused", "unknown"] = "unknown"
    traced: Literal["text", "image", "text+image"] = "text"
    earliest_appearance: Optional[Appearance] = None
    appearances: list[Appearance] = []
    c2pa_present: bool = False


# ----------------------------------------------------------------- Orchestrator API
class ExecutionStep(BaseModel):
    node: str
    ms: float
    status: str = "ok"


class AnalyzeResponse(BaseModel):
    job_id: str
    correlation_id: str = "-"
    modality: Modality
    executed: list[str]
    skipped: list[str]
    overall_verdict: str
    overall_confidence: float
    needs_review: bool
    summary: str
    image_forensics: Optional[dict] = None
    claim_verification: Optional[dict] = None
    provenance_tracing: Optional[dict] = None
    execution_log: list[ExecutionStep]

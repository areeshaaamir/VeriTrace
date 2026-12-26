"""Graph state and modality types for the LangGraph Orchestrator."""
import operator
from enum import Enum
from typing import Annotated, Optional, TypedDict

IMAGE_FORENSICS = "image_forensics"
CLAIM_VERIFICATION = "claim_verification"
PROVENANCE_TRACING = "provenance_tracing"
ALL_SERVICES = (IMAGE_FORENSICS, CLAIM_VERIFICATION, PROVENANCE_TRACING)


class Modality(str, Enum):
    TEXT = "text"
    IMAGE = "image"
    HYBRID = "hybrid"
    INVALID = "invalid"


def merge_results(left: dict, right: dict) -> dict:
    """Reducer: parallel service nodes each add their own key."""
    return {**(left or {}), **(right or {})}


class OrchestratorState(TypedDict, total=False):
    payload: dict
    correlation_id: str
    modality: str
    error: Optional[str]
    results: Annotated[dict, merge_results]
    trace: Annotated[list, operator.add]  # node names in the order they ran
    text_segments: list  # [{"source": "user_input" or "ocr", "text": ...}], user text first
    claim_text: str  # all segments joined; this is what Claim Verification (NLI) checks
    skipped: list
    summary: dict  # status, notice, timed_out and failed services

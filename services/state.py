"""Shared state that flows between every node in the graph (OR-02)."""
import operator
from typing import Annotated, Any, TypedDict


class FYPState(TypedDict, total=False):
    # Input payload
    job_id: str
    correlation_id: str             # X-Request-ID, forwarded to every service (GW-01)
    text: str | None
    image: Any                      # image reference: S3 URI, URL or file path

    # Set by the modality detector
    modality: str                   # TEXT_ONLY | IMAGE_ONLY | HYBRID | INVALID

    # Set by each service node
    image_result: dict
    claim_result: dict
    provenance_result: dict

    # Set by the aggregator
    final: dict

    # Execution log. The `operator.add` reducer lets parallel nodes
    # (Claim Verification + Provenance) append to it at the same time.
    execution_log: Annotated[list[dict], operator.add]

"""Graph nodes that call the three AI services."""
import time

from . import clients
from .logging_utils import log_entry


def _status(result: dict) -> str:
    return "ok" if result.get("status") == "completed" else "unavailable"


def image_forensics(state):
    start = time.perf_counter()
    result = clients.image_forensics(state.get("job_id", "local"), str(state["image"]), state.get("correlation_id"))
    return {"image_result": result, "execution_log": log_entry("image_forensics", start, _status(result))}


def claim_verification(state):
    start = time.perf_counter()
    # In hybrid mode the forensics result is already in the state, because forensics ran first.
    result = clients.claim_verification(state.get("job_id", "local"), state["text"], state.get("image_result"), state.get("correlation_id"))
    result["saw_forensics_result"] = "image_result" in state
    return {"claim_result": result, "execution_log": log_entry("claim_verification", start, _status(result))}


def provenance_tracing(state):
    start = time.perf_counter()
    image = state.get("image")
    result = clients.provenance_tracing(state.get("job_id", "local"), state.get("text"), str(image) if image else None,
                                         state.get("correlation_id"))
    return {"provenance_result": result, "execution_log": log_entry("provenance_tracing", start, _status(result))}

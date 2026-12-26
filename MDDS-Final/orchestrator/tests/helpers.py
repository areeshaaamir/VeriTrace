"""Fake AI services that remember when they were called."""
import asyncio
import base64
import io
import time

from PIL import Image

from orchestrator.graph import Orchestrator
from orchestrator.nodes import ClaimVerificationNode, ImageForensicsNode, ProvenanceTracingNode


def image_b64(fmt: str = "PNG") -> str:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 30, 30)).save(buf, format=fmt)
    return base64.b64encode(buf.getvalue()).decode()


class Recorder:
    """Stub service calls that record when each service ran and with which ID."""

    def __init__(self, forensics_delay: float = 0.0):
        self.calls: list[dict] = []
        self.forensics_delay = forensics_delay

    def call_for(self, name: str):
        async def call(payload: dict, correlation_id: str) -> dict:
            start = time.monotonic()
            if name == "image_forensics" and self.forensics_delay:
                await asyncio.sleep(self.forensics_delay)
            self.calls.append(
                {"service": name, "start": start, "end": time.monotonic(), "correlation_id": correlation_id}
            )
            return {"status": "stub", "service": name, "correlation_id": correlation_id}

        return call

    def services(self) -> list[str]:
        return [c["service"] for c in self.calls]

    def get(self, name: str) -> dict:
        return next(c for c in self.calls if c["service"] == name)


def make_orchestrator(recorder: Recorder) -> Orchestrator:
    return Orchestrator(
        image_forensics=ImageForensicsNode(recorder.call_for("image_forensics")),
        claim_verification=ClaimVerificationNode(recorder.call_for("claim_verification")),
        provenance_tracing=ProvenanceTracingNode(recorder.call_for("provenance_tracing")),
    )

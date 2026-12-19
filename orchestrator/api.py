"""HTTP API of the orchestrator (task S1-9).

Run:  uvicorn orchestrator.api:app --port 8000
Docs: http://localhost:8000/docs
"""
import os
import re
import uuid

import logging

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from shared import correlation
from shared.contracts import AnalyzeResponse

from . import config
from .graph import graph

ALL_SERVICES = ["image_forensics", "claim_verification", "provenance_tracing"]
ALLOWED_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_TEXT = 2000
MIN_TEXT_ONLY = 10

correlation.setup_logging("orchestrator")
log = logging.getLogger("mdds.orchestrator")

app = FastAPI(title="MDDS LangGraph Orchestrator", version="0.3.0")
app.add_middleware(correlation.CorrelationIdMiddleware)


def run_job(text: str | None, image_ref: str | None) -> AnalyzeResponse:
    job_id = "job-" + uuid.uuid4().hex[:10]
    cid = correlation.get()
    result = graph.invoke({"job_id": job_id, "correlation_id": cid, "text": text, "image": image_ref})
    log.info("job %s finished: modality=%s", job_id, result["modality"])
    if result["modality"] == "INVALID":
        raise HTTPException(422, "Submit some text, an image, or both.")
    steps = result.get("execution_log", [])
    executed = [e["node"] for e in steps if e["node"] in ALL_SERVICES]
    final = result["final"]
    return AnalyzeResponse(
        job_id=job_id, correlation_id=cid, modality=result["modality"], executed=executed,
        skipped=[s for s in ALL_SERVICES if s not in executed],
        image_forensics=result.get("image_result"), claim_verification=result.get("claim_result"),
        provenance_tracing=result.get("provenance_result"),
        execution_log=[{"node": e["node"], "ms": e["ms"], "status": e.get("status", "ok")} for e in steps],
        **final,
    )


def check_text(text: str | None, has_image: bool) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    if len(text) > MAX_TEXT:
        raise HTTPException(422, f"Text must be at most {MAX_TEXT} characters.")
    if not has_image and len(text) < MIN_TEXT_ONLY:
        raise HTTPException(422, f"A text claim must be at least {MIN_TEXT_ONLY} characters.")
    return text


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze(text: str | None = Form(None), image: UploadFile | None = File(None)):
    """Submit text, an image, or both (multipart form). The orchestrator decides which services run."""
    image_ref = None
    if image is not None and image.filename:
        if image.content_type not in ALLOWED_TYPES:
            raise HTTPException(415, "Only JPG, PNG and WEBP images are accepted.")
        data = await image.read()
        if len(data) > config.MAX_IMAGE_MB * 1024 * 1024:
            raise HTTPException(413, f"Images must be at most {config.MAX_IMAGE_MB:g} MB.")
        if not data:
            raise HTTPException(422, "The uploaded image is empty.")
        os.makedirs(config.UPLOAD_DIR, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(image.filename))[:80]
        image_ref = os.path.join(config.UPLOAD_DIR, uuid.uuid4().hex[:8] + "_" + safe)
        with open(image_ref, "wb") as f:
            f.write(data)
    return run_job(check_text(text, image_ref is not None), image_ref)


class AnalyzeByReference(BaseModel):
    text: str | None = None
    image_url: str | None = None


@app.post("/analyze/by-reference", response_model=AnalyzeResponse)
def analyze_by_reference(body: AnalyzeByReference):
    """For when the image is already stored (e.g. uploaded to S3 by the gateway)."""
    image_ref = (body.image_url or "").strip() or None
    return run_job(check_text(body.text, image_ref is not None), image_ref)


@app.get("/health")
def health():
    services = {}
    if config.MODE == "http":
        for name, url in (("image_forensics", config.IMAGE_FORENSICS_URL), ("claim_verification", config.CLAIM_VERIFICATION_URL),
                          ("provenance_tracing", config.PROVENANCE_URL)):
            try:
                services[name] = "ok" if httpx.get(url + "/health", timeout=3).status_code == 200 else "degraded"
            except httpx.HTTPError:
                services[name] = "down"
    return {"status": "ok", "mode": config.MODE, "services": services}

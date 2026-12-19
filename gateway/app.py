"""API Gateway: the single entry point for the web app (GW-01).

* attaches a correlation ID to every request and forwards it to the orchestrator,
* enforces tier-based rate limits (HTTP 429 with Retry-After),
* forwards verification requests to the orchestrator.

Run:  uvicorn gateway.app:app --port 8080
"""
import logging

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from shared import correlation

from . import config
from .rate_limit import RateLimitMiddleware, default_limiter

correlation.setup_logging("gateway")
log = logging.getLogger("mdds.gateway")

# Tests can set this to an httpx transport (e.g. ASGITransport around the orchestrator app).
transport = None

app = FastAPI(title="MDDS API Gateway", version="0.1.0")
limiter = default_limiter()
# Starlette runs the middleware added LAST first, so the correlation ID is set before the rate
# limiter runs, and 429 responses also carry the X-Request-ID header.
app.add_middleware(RateLimitMiddleware, limiter=limiter)
app.add_middleware(correlation.CorrelationIdMiddleware)


async def forward(method: str, path: str, **kwargs) -> JSONResponse:
    headers = correlation.outgoing_headers()
    log.info("forwarding to orchestrator %s", path)
    try:
        async with httpx.AsyncClient(transport=transport, base_url=config.ORCHESTRATOR_URL,
                                     timeout=config.ORCHESTRATOR_TIMEOUT) as client:
            r = await client.request(method, path, headers=headers, **kwargs)
    except httpx.HTTPError as e:
        log.error("orchestrator unreachable: %s", type(e).__name__)
        return JSONResponse({"detail": "The analysis service is unavailable. Please try again.",
                             "request_id": correlation.get()}, status_code=503)
    return JSONResponse(r.json(), status_code=r.status_code)


@app.post("/api/v1/verify")
async def verify(text: str | None = Form(None), image: UploadFile | None = File(None)):
    """Submit text, an image, or both. Returns the verdict report from the orchestrator."""
    data = {"text": text} if text is not None else {}
    files = None
    if image is not None and image.filename:
        files = {"image": (image.filename, await image.read(), image.content_type or "application/octet-stream")}
    return await forward("POST", "/analyze", data=data, files=files)


@app.post("/api/v1/verify/by-reference")
async def verify_by_reference(request: Request):
    return await forward("POST", "/analyze/by-reference", json=await request.json())


@app.get("/api/v1/health")
def health():
    return {"status": "ok", "service": "gateway"}

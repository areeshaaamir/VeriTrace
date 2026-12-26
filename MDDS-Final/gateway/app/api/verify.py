"""POST /api/v1/verify - the main endpoint.

    1. Turn the text / image into hashes
    2. Look in Redis for a saved verdict
    3. Found      -> return it (LangGraph is NOT called)
    4. Not found  -> LangGraph runs the AI checks
    5. Save the new verdict for next time
"""
from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..cache import SavedVerdict, VerdictCache, read_content
from ..correlation import get_request_id
from ..orchestrator_client import OrchestratorClient

log = logging.getLogger("gateway.verify")


class VerifyRequest(BaseModel):
    text: str | None = None
    image_b64: str | None = None  # the image file as base64 text


def build_verify_router(cache: VerdictCache, orchestrator: OrchestratorClient) -> APIRouter:
    router = APIRouter()

    @router.post("/api/v1/verify")
    async def verify(body: VerifyRequest) -> JSONResponse:
        started = time.perf_counter()
        try:
            (body.text or "").encode()
        except UnicodeEncodeError:
            raise HTTPException(422, "text contains a broken character")

        # 1. Hash
        content = await asyncio.to_thread(read_content, body.text, body.image_b64)

        # 2. Look in Redis
        saved = await cache.find(content) if content else None

        # 3. Found: return the saved verdict
        if saved:
            return saved_response(saved, started)

        # 4. Not found: run the AI checks
        log.info("cache MISS, calling the Orchestrator")
        status, answer = await orchestrator.check(body.model_dump())

        # 5. Save for next time
        if content and status == 200:
            await cache.save(content, answer)
        return JSONResponse(answer, status, headers={"X-Cache": "MISS"})

    return router


def saved_response(saved: SavedVerdict, started: float) -> JSONResponse:
    milliseconds = (time.perf_counter() - started) * 1000
    log.info("cache HIT (%s) in %.1f ms", saved.match, milliseconds)
    return JSONResponse(
        {**saved.answer, "correlation_id": get_request_id(),
         "cache": {"match": saved.match, "saved_at": saved.saved_at}},
        headers={"X-Cache": "HIT", "X-Cache-Match": saved.match,
                 "X-Cache-Time-Ms": f"{milliseconds:.1f}"},
    )

"""Calls the LangGraph Orchestrator, which runs the AI checks."""
from __future__ import annotations

import logging

import httpx
from fastapi import HTTPException

from .correlation import get_request_id, outgoing_headers

log = logging.getLogger("gateway.orchestrator")


class OrchestratorClient:
    def __init__(self, http: httpx.AsyncClient, base_url: str):
        self.http = http
        self.url = base_url.rstrip("/") + "/orchestrate"

    async def check(self, payload: dict) -> tuple[int, dict]:
        """Return (HTTP status, answer)."""
        # The Orchestrator calls the request ID "X-Correlation-ID", so send that name too.
        headers = outgoing_headers({"X-Correlation-ID": get_request_id() or ""})
        try:
            response = await self.http.post(self.url, json=payload, headers=headers)
            answer = response.json()
        except httpx.TimeoutException:
            log.error("Orchestrator timed out")
            raise HTTPException(504, "Orchestrator timed out")
        except (httpx.RequestError, ValueError):
            log.error("Orchestrator is down or sent an unreadable answer")
            raise HTTPException(502, "Orchestrator unavailable")
        if not isinstance(answer, dict):
            raise HTTPException(502, "Orchestrator sent an unexpected answer")
        return response.status_code, answer

"""Orchestrator FastAPI service. Run: uvicorn orchestrator.app:create_app --factory --port 8001"""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .correlation import CorrelationIdMiddleware, configure_logging, get_id

from .graph import Orchestrator

log = logging.getLogger("orchestrator.app")


def create_app(orchestrator: Orchestrator | None = None) -> FastAPI:
    configure_logging()
    orch = orchestrator or Orchestrator()
    app = FastAPI(title="Verification Orchestrator")
    app.add_middleware(CorrelationIdMiddleware)

    @app.post("/orchestrate")
    async def orchestrate(request: Request):
        try:
            payload = await request.json()
        except ValueError:
            return JSONResponse({"detail": "body must be JSON"}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "body must be a JSON object"}, status_code=422)
        log.info("orchestration started")
        outcome = await orch.run(payload, get_id())
        status = 422 if orch.is_rejected(outcome) else 200
        return JSONResponse(outcome, status_code=status)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app

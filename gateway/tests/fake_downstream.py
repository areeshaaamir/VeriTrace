"""STUB downstream microservice, using the same correlation middleware a real one would."""
import logging

from fastapi import FastAPI, HTTPException, Request

from app.correlation import CorrelationIdMiddleware, get_request_id

log = logging.getLogger("fake_downstream")

TEST_ROUTES = {
    "/api/v1/image-forensics": "http://img",
    "/api/v1/misinfo": "http://misinfo",
}


def create_downstream() -> FastAPI:
    app = FastAPI()
    app.add_middleware(CorrelationIdMiddleware)

    @app.post("/api/v1/image-forensics/analyze")
    async def analyze(request: Request):
        log.info("analysis started")
        return {"verdict": "stub", "seen_request_id": get_request_id(),
                "x_api_key_seen": request.headers.get("x-api-key")}

    @app.get("/api/v1/misinfo/check")
    async def check(q: str = ""):
        return {"q": q, "seen_request_id": get_request_id()}

    @app.get("/api/v1/misinfo/boom")
    async def boom():
        raise HTTPException(status_code=418, detail="teapot")

    return app

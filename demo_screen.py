"""Demo screen for the browser. Run: python demo_screen.py

The gateway, the verdict cache and the LangGraph Orchestrator are the real project code.
Only the three AI services are simulated, so you can make one slow or broken and see what happens.
"""
import asyncio
import logging
import socket
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Literal

sys.dont_write_bytecode = True  # no __pycache__ folders
ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "gateway"))

import fakeredis  # noqa: E402
import httpx  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from app.main import create_app as create_gateway  # noqa: E402
from orchestrator.app import create_app as create_orchestrator  # noqa: E402
from orchestrator.graph import Orchestrator  # noqa: E402
from orchestrator.nodes import (  # noqa: E402
    DEFAULT_TIMEOUTS, ClaimVerificationNode, ImageForensicsNode, ProvenanceTracingNode)

NODES = {node.name: node for node in (ImageForensicsNode, ClaimVerificationNode, ProvenanceTracingNode)}
DEMO_LIMIT = 3  # seconds, shorter than the real limits so that nobody waits long
Behaviour = Literal["ok", "slow", "fail"]


class Settings(BaseModel):
    image_forensics: Behaviour = "ok"
    claim_verification: Behaviour = "ok"
    provenance_tracing: Behaviour = "ok"
    ocr_text: str | None = None  # what Tesseract would read from the picture


def create_screen() -> FastAPI:
    settings = Settings()
    progress: dict[str, str] = {}
    redis = fakeredis.aioredis.FakeRedis()

    def simulated_service(name: str):
        async def call(payload: dict, correlation_id: str) -> dict:
            progress[name] = "running"
            behaviour = getattr(settings, name)
            try:
                await asyncio.sleep(60 if behaviour == "slow" else 0.5)
            except asyncio.CancelledError:
                progress[name] = "timeout"
                raise
            if behaviour == "fail":
                progress[name] = "error"
                raise RuntimeError("failure chosen on the demo screen")
            progress[name] = "ok"
            answer = {"status": "ok", "simulated": True}
            if name == ImageForensicsNode.name:
                answer["ocr_text"] = settings.ocr_text
            if name == ClaimVerificationNode.name:
                answer["checked_text"] = payload["text"]
            return answer
        return call

    orchestrator = create_orchestrator(Orchestrator(
        **{name: node(simulated_service(name), timeout=DEMO_LIMIT) for name, node in NODES.items()}))
    gateway = create_gateway(transport=httpx.ASGITransport(app=orchestrator), redis=redis,
                             orchestrator_url="http://orchestrator")
    screen = FastAPI(lifespan=lambda _: gateway.router.lifespan_context(gateway))

    @screen.get("/")
    async def page():
        return FileResponse(ROOT / "demo_screen.html")

    @screen.get("/demo/limits")
    async def limits():
        return {"demo": DEMO_LIMIT, "real": DEFAULT_TIMEOUTS}

    @screen.get("/demo/progress")
    async def get_progress():
        return progress

    @screen.post("/demo/settings")
    async def change_settings(new: Settings, forget: bool = False):
        """Called before every check. Saved answers are cleared when a setting changes."""
        nonlocal settings
        if forget or new != settings:
            await redis.flushall()
        settings = new
        progress.clear()
        return settings

    screen.mount("/", gateway)
    return screen


def free_port() -> int:
    for port in range(8080, 8100):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) != 0:
                return port
    sys.exit("Ports 8080 to 8099 are all in use. Close some programs and try again.")


if __name__ == "__main__":
    address = f"http://127.0.0.1:{(port := free_port())}"
    print(f"Demo screen: {address}\nKeep this window open. Press Ctrl+C to stop.")
    logging.disable(logging.CRITICAL)  # chosen failures would fill this window with errors
    threading.Timer(1.5, webbrowser.open, [address]).start()
    uvicorn.run(create_screen(), host="127.0.0.1", port=port, log_level="critical")

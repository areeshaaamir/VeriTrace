"""DEMO ONLY: the real LangGraph routing, plus a 2 second wait and a FAKE verdict.

The three AI services are still stubs, so no real verdict exists yet. Delete this file
when the real services and the combined verdict are ready.

Run: uvicorn orchestrator.demo:create_demo_app --factory --port 8001
"""
import asyncio

from .app import create_app
from .graph import Orchestrator


class DemoOrchestrator(Orchestrator):
    async def run(self, payload: dict, correlation_id: str) -> dict:
        outcome = await super().run(payload, correlation_id)
        if not self.is_rejected(outcome):
            await asyncio.sleep(2)  # pretend the AI models are working
            outcome["verdict"] = {"label": "misleading", "confidence": 0.9, "placeholder": True}
        return outcome


def create_demo_app():
    return create_app(DemoOrchestrator())

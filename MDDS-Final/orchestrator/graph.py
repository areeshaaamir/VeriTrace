"""LangGraph Orchestrator.

detect_modality --text-----------> consolidate_text
                --image|hybrid---> image_forensics (+ OCR) --> consolidate_text
                --invalid--------> reject

consolidate_text --any text (user or OCR)--> claim_verification + provenance_tracing --> aggregate
                 --no text at all----------> provenance_tracing -----------------------> aggregate
"""
import logging

from langgraph.graph import END, START, StateGraph

from .detector import CONSOLIDATE, REJECT, ModalityDetector
from .nodes import (
    ClaimVerificationNode,
    ImageForensicsNode,
    ProvenanceTracingNode,
    ResultAggregator,
    ServiceNode,
    TextConsolidator,
)
from .state import (
    ALL_SERVICES,
    CLAIM_VERIFICATION,
    IMAGE_FORENSICS,
    PROVENANCE_TRACING,
    Modality,
    OrchestratorState,
)

log = logging.getLogger("orchestrator.graph")


class Orchestrator:
    def __init__(
        self,
        image_forensics: ServiceNode | None = None,
        claim_verification: ServiceNode | None = None,
        provenance_tracing: ServiceNode | None = None,
        detector: ModalityDetector | None = None,
    ):
        self.detector = detector or ModalityDetector()
        self.nodes = {
            IMAGE_FORENSICS: image_forensics or ImageForensicsNode(),
            CLAIM_VERIFICATION: claim_verification or ClaimVerificationNode(),
            PROVENANCE_TRACING: provenance_tracing or ProvenanceTracingNode(),
        }
        self.aggregator = ResultAggregator()
        self.graph = self.build_graph()

    def build_graph(self):
        g = StateGraph(OrchestratorState)
        g.add_node("detect_modality", self._detect)
        for name, node in self.nodes.items():
            g.add_node(name, node)
        g.add_node(CONSOLIDATE, TextConsolidator())
        g.add_node(REJECT, self._reject)
        g.add_node("aggregate", self.aggregator)

        g.add_edge(START, "detect_modality")
        g.add_conditional_edges(
            "detect_modality",
            self.detector.route,
            [IMAGE_FORENSICS, CONSOLIDATE, REJECT],
        )
        g.add_edge(IMAGE_FORENSICS, CONSOLIDATE)
        g.add_conditional_edges(
            CONSOLIDATE,
            self.detector.route_after_consolidation,
            [CLAIM_VERIFICATION, PROVENANCE_TRACING],
        )
        g.add_edge(CLAIM_VERIFICATION, "aggregate")
        g.add_edge(PROVENANCE_TRACING, "aggregate")
        g.add_edge("aggregate", END)
        g.add_edge(REJECT, END)
        return g.compile()

    async def _detect(self, state: OrchestratorState) -> dict:
        modality, error = self.detector.detect(state["payload"])
        log.info("modality detected: %s", modality.value)
        return {"modality": modality.value, "error": error, "trace": ["detect_modality"]}

    async def _reject(self, state: OrchestratorState) -> dict:
        log.info("payload rejected: %s", state.get("error"))
        return {"skipped": list(ALL_SERVICES), "trace": [REJECT],
                "summary": {"status": "rejected", "notice": None, "timed_out": [], "failed": []}}

    async def run(self, payload: dict, correlation_id: str) -> dict:
        final = await self.graph.ainvoke(
            {"payload": payload, "correlation_id": correlation_id, "results": {}, "trace": []}
        )
        return {
            "correlation_id": correlation_id,
            "modality": final["modality"],
            **final["summary"],  # status, notice, timed_out, failed
            "error": final.get("error"),
            "claim_text": final.get("claim_text", ""),
            "text_segments": final.get("text_segments", []),
            "results": final.get("results", {}),
            "skipped": final.get("skipped", []),
            "trace": final.get("trace", []),
        }

    @staticmethod
    def is_rejected(outcome: dict) -> bool:
        return outcome["modality"] == Modality.INVALID.value

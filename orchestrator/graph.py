"""LangGraph Orchestrator: routes payloads by modality (OR-01).

AC1: TEXT_ONLY            -> claim_verification + provenance_tracing (forensics skipped)
AC2: IMAGE_ONLY / HYBRID  -> image_forensics FIRST, then downstream checks
All paths end in `aggregate`, which builds the overall verdict.
"""
from langgraph.graph import END, START, StateGraph

from .aggregator import aggregate
from .modality_detector import HYBRID, IMAGE_ONLY, TEXT_ONLY, detect_modality
from .nodes import claim_verification, image_forensics, provenance_tracing
from .state import FYPState


def route_by_modality(state):
    modality = state["modality"]
    if modality == TEXT_ONLY:
        return ["claim_verification", "provenance_tracing"]   # parallel, no forensics
    if modality in (IMAGE_ONLY, HYBRID):
        return "image_forensics"                              # forensics first
    return END                                                # INVALID: run nothing


def route_after_forensics(state):
    if state["modality"] == HYBRID:
        return ["claim_verification", "provenance_tracing"]
    return "provenance_tracing"                               # image-only: no text claim


def build_graph():
    builder = StateGraph(FYPState)

    builder.add_node("detect_modality", detect_modality)
    builder.add_node("image_forensics", image_forensics)
    builder.add_node("claim_verification", claim_verification)
    builder.add_node("provenance_tracing", provenance_tracing)
    builder.add_node("aggregate", aggregate)

    builder.add_edge(START, "detect_modality")

    # path_map lists every possible destination, so the graph diagram is accurate
    builder.add_conditional_edges(
        "detect_modality", route_by_modality,
        ["claim_verification", "provenance_tracing", "image_forensics", END],
    )
    builder.add_conditional_edges(
        "image_forensics", route_after_forensics,
        ["claim_verification", "provenance_tracing"],
    )

    builder.add_edge("claim_verification", "aggregate")
    builder.add_edge("provenance_tracing", "aggregate")
    builder.add_edge("aggregate", END)
    return builder.compile()


graph = build_graph()

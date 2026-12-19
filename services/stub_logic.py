"""Deterministic STUB logic for the three AI services (tasks S1-15, S1-16).

These are NOT real models. They return contract-shaped results based on simple keyword
rules so the orchestrator can be integrated and demonstrated end to end. Each service owner
replaces the body of their function with real model inference, keeping the same contract.
"""
from shared.contracts import (Appearance, ClaimVerificationRequest, ClaimVerificationResponse, Evidence,
                              ImageForensicsRequest, ImageForensicsResponse, ProvenanceRequest,
                              ProvenanceResponse, Region)

STUB_NOTE = "[stub result] "


def image_forensics(req: ImageForensicsRequest) -> ImageForensicsResponse:
    name = req.image_ref.lower()
    if any(k in name for k in ("ai_", "generated", "midjourney", "synthetic")):
        return ImageForensicsResponse(verdict="ai_generated", ai_generated_prob=0.91, manipulation_score=0.2,
                                      confidence=0.88, explanation=STUB_NOTE + "High probability the image was produced by an image generator.")
    if any(k in name for k in ("edited", "fake", "spliced")):
        return ImageForensicsResponse(verdict="manipulated", ai_generated_prob=0.12, manipulation_score=0.83, confidence=0.8,
                                      suspicious_regions=[Region(x=420, y=180, width=160, height=120, score=0.83)],
                                      explanation=STUB_NOTE + "One region shows signs of splicing.")
    return ImageForensicsResponse(verdict="authentic", ai_generated_prob=0.09, manipulation_score=0.05, confidence=0.86,
                                  explanation=STUB_NOTE + "No signs of generation or editing were found.")


KNOWN_CLAIMS = {
    "free laptop": ("supported", 0.82, "Government announces laptop scheme for university students", "supports"),
    "internet shutdown": ("unverified", 0.45, "No official notice of a nationwide shutdown found", "neutral"),
    "lahore yesterday": ("refuted", 0.84, "Same photo reported from a 2019 rally in another city", "refutes"),
}


def claim_verification(req: ClaimVerificationRequest) -> ClaimVerificationResponse:
    text = req.claim_text.lower()
    for key, (verdict, conf, title, stance) in KNOWN_CLAIMS.items():
        if key in text:
            return ClaimVerificationResponse(
                verdict=verdict, confidence=conf, claim=req.claim_text,
                evidence=[Evidence(title=title, url="https://example.org/evidence/" + key.replace(" ", "-"),
                                   source="stub evidence store", stance=stance)],
                explanation=STUB_NOTE + f"Matched evidence: {title}.")
    return ClaimVerificationResponse(verdict="unverified", confidence=0.4, claim=req.claim_text,
                                     explanation=STUB_NOTE + "Not enough evidence was found to verify this claim.")


def provenance_tracing(req: ProvenanceRequest) -> ProvenanceResponse:
    traced = "text+image" if (req.text and req.image_ref) else ("image" if req.image_ref else "text")
    name = (req.image_ref or "").lower()
    if any(k in name for k in ("protest", "old", "reused")):
        first = Appearance(url="https://example.org/news/2019/rally", first_seen="2019-03-14", title="Rally photo, 2019")
        return ProvenanceResponse(verdict="reused", traced=traced, confidence=0.85, earliest_appearance=first,
                                  appearances=[first, Appearance(url="https://example.org/post/2022", first_seen="2022-06-02")],
                                  explanation=STUB_NOTE + "The image appeared online in 2019, before the claimed event.")
    return ProvenanceResponse(verdict="unknown", traced=traced, confidence=0.5,
                              explanation=STUB_NOTE + "No earlier appearances were found.")

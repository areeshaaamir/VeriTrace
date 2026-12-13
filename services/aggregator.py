"""Combines the service results into one verdict (OR-02, RH-01, FR-01)."""
import time

from . import config
from .logging_utils import log_entry


def _ok(r):
    return r if r and r.get("status") == "completed" else None


def combine(state) -> dict:
    img, claim, prov = _ok(state.get("image_result")), _ok(state.get("claim_result")), _ok(state.get("provenance_result"))
    ran = [k for k in ("image_result", "claim_result", "provenance_result") if k in state]
    failed = [state[k]["service"] for k in ran if state[k].get("status") != "completed"]

    verdict, conf, summary = "Unverified", 0.4, "Not enough evidence to reach a verdict."
    if img and img["verdict"] == "ai_generated" and img["ai_generated_prob"] >= config.AI_IMAGE_THRESHOLD:
        verdict, conf, summary = "AI-generated image", img["confidence"], "The image is likely produced by an AI image generator."
    elif img and img["verdict"] == "manipulated":
        verdict, conf, summary = "Manipulated image", img["confidence"], "Parts of the image appear to have been edited."
    elif claim and claim["verdict"] == "refuted" and prov and prov["verdict"] == "reused":
        verdict = "Misleading - old image, false context"
        conf = round((claim["confidence"] + prov["confidence"]) / 2, 2)
        summary = "The image is older than the claimed event and the caption's claim is refuted by evidence."
    elif claim and claim["verdict"] == "refuted":
        verdict, conf, summary = "False", claim["confidence"], "Evidence contradicts the claim."
    elif prov and prov["verdict"] == "reused":
        verdict, conf, summary = "Reused content - check the context", prov["confidence"], "The content appeared online before."
    elif claim and claim["verdict"] == "supported":
        verdict, conf, summary = "Supported", claim["confidence"], "Evidence supports the claim."
    elif claim and claim["verdict"] == "missing_context":
        verdict, conf, summary = "Missing context", claim["confidence"], "The claim is partly true but misses important context."
    elif img and img["verdict"] == "authentic" and not claim:
        verdict, conf, summary = "No signs of manipulation", img["confidence"], "No signs of AI generation or editing were found."

    if failed:
        conf = round(conf * 0.8, 2)
        summary += " Some checks could not run: " + ", ".join(f.replace("_", " ") for f in failed) + "."
    return {"overall_verdict": verdict, "overall_confidence": round(conf, 2),
            "needs_review": conf < config.REVIEW_THRESHOLD or bool(failed), "summary": summary}


def aggregate(state):
    start = time.perf_counter()
    return {"final": combine(state), "execution_log": log_entry("aggregate", start)}

"""The rules for saving and reusing a verdict. Change the behaviour of the cache here.

Expected answer from the Orchestrator:
    {"results": {"claim_verification": {"status": "ok"}},
     "verdict": {"label": "misleading", "confidence": 0.91}}
"""
from __future__ import annotations

ONE_HOUR = 3600
SURE_FROM = 0.6  # confidence needed to keep a verdict for the full time

FAILED_STATUSES = {"error", "failed", "timeout"}
# "Not a real photo" labels. digital_art = artwork or a poster, not necessarily harmful.
WARNING_LABELS = {"fake", "false", "misleading", "manipulated", "ai_generated", "digital_art"}


def get_verdict(answer: dict) -> dict:
    verdict = answer.get("verdict")
    return verdict if isinstance(verdict, dict) else {}


def can_save(answer: dict) -> bool:
    """Never save an error, or an answer where one of the AI services failed."""
    results = answer.get("results")
    if answer.get("error") or not isinstance(results, dict) or not results:
        return False
    return not any(isinstance(r, dict) and r.get("status") in FAILED_STATUSES
                   for r in results.values())


def seconds_to_keep(answer: dict, full_time: int) -> int:
    """Sure verdicts stay for the full time. Unsure or missing ones are checked again sooner."""
    confidence = get_verdict(answer).get("confidence")
    is_sure = isinstance(confidence, (int, float)) and confidence >= SURE_FROM
    return full_time if is_sure else min(ONE_HOUR, full_time)


def can_reuse_for_similar_image(answer: dict) -> bool:
    """A pHash match may repeat a warning, but must never tell a user "this is authentic".

    A copy that only LOOKS the same could hide an edit, so it gets a full check instead.
    """
    return str(get_verdict(answer).get("label", "")).lower() in WARNING_LABELS

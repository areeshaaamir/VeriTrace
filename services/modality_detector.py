"""Decides whether the payload is text, image, both, or empty."""
import time

from .logging_utils import log_entry

TEXT_ONLY, IMAGE_ONLY, HYBRID, INVALID = "TEXT_ONLY", "IMAGE_ONLY", "HYBRID", "INVALID"


def detect_modality(state):
    start = time.perf_counter()
    text = state.get("text") or ""          # handles missing key AND None
    image = state.get("image")

    has_text = bool(str(text).strip())
    has_image = image is not None and str(image).strip() != ""

    if has_text and has_image:
        modality = HYBRID
    elif has_text:
        modality = TEXT_ONLY
    elif has_image:
        modality = IMAGE_ONLY
    else:
        modality = INVALID

    return {"modality": modality,
            "execution_log": log_entry("detect_modality", start)}

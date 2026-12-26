"""Modality detection and routing rules."""
import base64
import binascii
import io

from PIL import Image

from .state import (
    CLAIM_VERIFICATION,
    IMAGE_FORENSICS,
    PROVENANCE_TRACING,
    Modality,
    OrchestratorState,
)

REJECT = "reject"
CONSOLIDATE = "consolidate_text"


class ModalityDetector:
    """Payload shape: {"text": str | None, "image_b64": str | None}."""

    def detect(self, payload: dict) -> tuple[Modality, str | None]:
        text = payload.get("text")
        has_text = isinstance(text, str) and text.strip() != ""
        image = payload.get("image_b64")
        has_image = image not in (None, "")

        if has_image:
            if not self._decodable(image):
                return Modality.INVALID, "image could not be decoded"
            return (Modality.HYBRID if has_text else Modality.IMAGE), None
        if has_text:
            return Modality.TEXT, None
        return Modality.INVALID, "payload has no text or image"

    @staticmethod
    def _decodable(image_b64: object) -> bool:
        if not isinstance(image_b64, str):
            return False
        try:
            raw = base64.b64decode(image_b64, validate=True)
            Image.open(io.BytesIO(raw)).verify()
            return True
        # Pillow raises SyntaxError for a damaged PNG and DecompressionBombError for a huge picture.
        except (binascii.Error, ValueError, OSError, SyntaxError, Image.DecompressionBombError):
            return False

    def route(self, state: OrchestratorState) -> str:
        """Edge after detection. Text skips Image Forensics; image and hybrid start with it."""
        modality = state["modality"]
        if modality == Modality.TEXT:
            return CONSOLIDATE
        if modality in (Modality.IMAGE, Modality.HYBRID):
            return IMAGE_FORENSICS
        return REJECT

    def route_after_consolidation(self, state: OrchestratorState) -> list[str]:
        """Claim Verification runs when there is any text, from the user or read from the image."""
        if state["claim_text"]:
            return [CLAIM_VERIFICATION, PROVENANCE_TRACING]  # parallel
        return [PROVENANCE_TRACING]

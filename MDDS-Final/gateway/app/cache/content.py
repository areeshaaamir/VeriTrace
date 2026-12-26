"""Turn a request into hashes that Redis can look up.

    text only      hash of the cleaned text
    image only     hash of the file + pHash
    text + image   all of them together, because a real photo with a new
                   caption is a new claim and needs a new check
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import logging
from dataclasses import dataclass
from functools import cached_property

from .clean_text import clean_text
from .image_look import ImageLook, describe_image

log = logging.getLogger("gateway.cache")

NO_TEXT = "no-text"


def make_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Content:
    text_hash: str = NO_TEXT
    image_bytes: bytes | None = None

    @cached_property
    def exact_key(self) -> str:
        """Matches only the same cleaned text and the same image file."""
        if self.image_bytes is None:
            return f"text:{self.text_hash}"
        return f"image:{self.text_hash}:file:{make_hash(self.image_bytes)}"

    @cached_property
    def look(self) -> ImageLook | None:
        """pHash and thumbnail. Worked out once, only when needed."""
        if self.image_bytes is None:
            return None
        try:
            return describe_image(self.image_bytes)
        except Exception as error:  # broken image: the Orchestrator will reject it
            log.info("pHash skipped: %s", type(error).__name__)
            return None

    @property
    def similar_key(self) -> str | None:
        """Matches the same cleaned text and an image with the same pHash."""
        return f"image:{self.text_hash}:phash:{self.look.phash}" if self.look else None


def read_content(text: str | None, image_b64: str | None) -> Content | None:
    """None means there is nothing to look up (empty request or unreadable image)."""
    content = Content()
    if text and text.strip():
        content.text_hash = make_hash(clean_text(text).encode("utf-8", "surrogatepass"))
    if image_b64:
        try:
            content.image_bytes = base64.b64decode(image_b64, validate=True)
        except (binascii.Error, ValueError):
            return None
    if content.text_hash == NO_TEXT and content.image_bytes is None:
        return None
    return content

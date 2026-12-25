"""Step 1 for images: describe how a picture LOOKS.

A normal hash changes completely when a photo is recompressed (for example by WhatsApp).
A pHash is made from the pattern of light and dark areas, so it usually stays the same.

pHash also ignores small edits, such as a changed face. That would be dangerous here, so
we keep a tiny grey thumbnail too and compare it before trusting a pHash match.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

import imagehash
import numpy as np
from PIL import Image, ImageOps

THUMBNAIL_SIZE = 64  # pixels per side
BLOCK = 8  # the thumbnail is compared in blocks of 8 x 8 pixels
BLANK_LIMIT = 2.0  # less contrast than this = a blank picture
EDIT_LIMIT = 0.9  # more grey-level change than this in one block = edited (see README)


@dataclass(frozen=True)
class ImageLook:
    phash: str  # 16 hex characters = 64 bits
    thumbnail: bytes  # 64 x 64 grey pixels


def describe_image(image_bytes: bytes) -> ImageLook | None:
    """Return the pHash and thumbnail. None for blank pictures, which all share one pHash."""
    with Image.open(io.BytesIO(image_bytes)) as image:
        image.draft("L", (512, 512))  # JPEG only: open a smaller version, much faster
        # Phones often store a photo sideways plus a "rotate me" tag: turn it upright first.
        grey = ImageOps.exif_transpose(image.convert("L"))

    small = np.asarray(grey.resize((THUMBNAIL_SIZE, THUMBNAIL_SIZE), Image.Resampling.LANCZOS))
    if small.std() < BLANK_LIMIT:
        return None
    return ImageLook(phash=str(imagehash.phash(grey, hash_size=8)), thumbnail=small.tobytes())


def warm_up() -> None:
    """Process one small picture at startup.

    The pHash library loads its maths code on first use, which can take seconds.
    Doing it here means the first real user does not have to wait for it.
    """
    pattern = np.arange(THUMBNAIL_SIZE**2, dtype=np.uint32).reshape(THUMBNAIL_SIZE, THUMBNAIL_SIZE) % 251
    file = io.BytesIO()
    Image.fromarray(pattern.astype(np.uint8)).save(file, "JPEG")
    describe_image(file.getvalue())


def looks_edited(thumbnail_a: bytes, thumbnail_b: bytes) -> bool:
    """True when one area of the picture changed.

    Recompressing changes every block a tiny bit. An edit changes a few blocks a lot.
    So we measure the average change in each block and look at the biggest one.
    """
    if len(thumbnail_a) != len(thumbnail_b):
        return True
    a = np.frombuffer(thumbnail_a, np.uint8).astype(int).reshape(THUMBNAIL_SIZE, THUMBNAIL_SIZE)
    b = np.frombuffer(thumbnail_b, np.uint8).astype(int).reshape(THUMBNAIL_SIZE, THUMBNAIL_SIZE)
    blocks = THUMBNAIL_SIZE // BLOCK
    change_per_block = np.abs(a - b).reshape(blocks, BLOCK, blocks, BLOCK).mean(axis=(1, 3))
    return bool(change_per_block.max() > EDIT_LIMIT)

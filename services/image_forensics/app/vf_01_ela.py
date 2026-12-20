from __future__ import annotations

from io import BytesIO
from typing import Any

import numpy as np
from PIL import Image, ImageChops


def compute_ela_residuals(
    image_bytes: bytes,
    quality: int = 90,
    high_error_threshold: int = 25,
) -> dict[str, Any]:
    """Compute JPEG Error Level Analysis (ELA) residuals from raw image bytes."""
    if not image_bytes:
        raise ValueError("image_bytes must be non-empty for ELA computation.")
    if not (1 <= quality <= 100):
        raise ValueError("quality must be between 1 and 100.")

    with Image.open(BytesIO(image_bytes)) as src:
        original_rgb = src.convert("RGB")

    # Re-compress at a fixed JPEG quality in memory without mutating caller bytes.
    buffer = BytesIO()
    original_rgb.save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)

    with Image.open(buffer) as recompressed:
        recompressed_rgb = recompressed.convert("RGB")

    diff_img = ImageChops.difference(original_rgb, recompressed_rgb)
    diff_arr = np.asarray(diff_img, dtype=np.float32)

    raw_max = float(diff_arr.max()) if diff_arr.size else 0.0
    scale = 255.0 / raw_max if raw_max > 0 else 1.0
    normalized_arr = np.clip(diff_arr * scale, 0, 255).astype(np.uint8)

    preview_buf = BytesIO()
    Image.fromarray(normalized_arr, mode="RGB").save(preview_buf, format="PNG")

    per_pixel_max = diff_arr.max(axis=2) if diff_arr.size else np.array([])
    high_error_ratio = (
        float((per_pixel_max >= high_error_threshold).mean())
        if per_pixel_max.size
        else 0.0
    )

    return {
        "quality": quality,
        "width": original_rgb.width,
        "height": original_rgb.height,
        "residual_stats": {
            "mean_error": float(diff_arr.mean()) if diff_arr.size else 0.0,
            "max_error": raw_max,
            "high_error_threshold": high_error_threshold,
            "high_error_ratio": high_error_ratio,
        },
        "normalized_residual_rgb": normalized_arr,
        "residual_png_bytes": preview_buf.getvalue(),
    }

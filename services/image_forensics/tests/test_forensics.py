from __future__ import annotations

from io import BytesIO
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.im_01_validation import ImageValidationError, validate_image_payload
from app.im_02_normalization import normalize_for_inference
from app.im_03_exif import extract_exif_metadata
from app.im_04_exif_anamoly import detect_exif_software_anomaly
from app.im_05_timestamp_check import check_exif_timestamp_consistency
from app.im_07_phash import compute_phash, phash_hamming_distance
from app.im_09_url_media import UrlMediaError, extract_media_from_url
from app.vf_01_ela import compute_ela_residuals


def _make_image_bytes(
    fmt: str = "PNG",
    mode: str = "RGB",
    size: tuple[int, int] = (320, 240),
    color=(120, 180, 240),
    draw_shape: bool = False,
) -> bytes:
    """Helper to generate valid image bytes in memory for tests."""
    if mode == "RGBA":
        img = Image.new("RGBA", size, (*color[:3], 128))
    elif mode == "LA":
        img = Image.new("LA", size, (150, 128))
    else:
        img = Image.new("RGB", size, color[:3])

    if draw_shape:
        drawer = ImageDraw.Draw(img)
        shape_fill = 20 if mode == "LA" else (20, 20, 20)
        drawer.rectangle(
            [size[0] // 4, size[1] // 4, (size[0] * 3) // 4, (size[1] * 3) // 4],
            fill=shape_fill,
        )

    buf = BytesIO()
    save_kwargs = {"format": fmt}
    if fmt.upper() == "JPEG":
        img = img.convert("RGB")
    img.save(buf, **save_kwargs)
    return buf.getvalue()


# --- IM-01: Validation & HTTP 422 ---


@pytest.mark.parametrize(
    ("fmt", "mime"),
    [
        ("JPEG", "image/jpeg"),
        ("PNG", "image/png"),
        ("WEBP", "image/webp"),
    ],
)
def test_im01_valid_formats_pass(fmt: str, mime: str) -> None:
    raw = _make_image_bytes(fmt=fmt, mode="RGB", size=(160, 120))
    result = validate_image_payload(raw, content_type=mime)

    assert result["valid"] is True
    assert result["format"] == fmt
    assert result["width"] == 160
    assert result["height"] == 120


def test_im01_disguised_file_raises_422() -> None:
    fake_jpg = b"this is not a real jpeg even if saved as .jpg"
    with pytest.raises(ImageValidationError) as exc_info:
        validate_image_payload(fake_jpg, content_type="image/jpeg")

    assert exc_info.value.status_code == 422


def test_im01_mime_mismatch_raises_422() -> None:
    png_bytes = _make_image_bytes(fmt="PNG", mode="RGB")
    with pytest.raises(ImageValidationError) as exc_info:
        validate_image_payload(png_bytes, content_type="image/jpeg")

    assert exc_info.value.status_code == 422


def test_im01_truncated_jpeg_raises_422() -> None:
    valid_jpg = _make_image_bytes(fmt="JPEG", mode="RGB", size=(400, 400), draw_shape=True)
    truncated = valid_jpg[: len(valid_jpg) // 2]

    with pytest.raises(ImageValidationError) as exc_info:
        validate_image_payload(truncated, content_type="image/jpeg")

    assert exc_info.value.status_code == 422


# --- IM-02: Normalization & Original Preservation ---


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "LA"])
def test_im02_normalizes_to_rgb_and_preserves_original(mode: str) -> None:
    original = _make_image_bytes(fmt="PNG", mode=mode, size=(500, 300), draw_shape=True)
    out = normalize_for_inference(original, target_size=(224, 224))

    assert out["original_bytes"] == original
    assert out["mode"] == "RGB"
    assert out["normalized_size"] == (224, 224)


# --- IM-03: EXIF Extraction ---


def test_im03_extracts_exif_when_present() -> None:
    img = Image.new("RGB", (200, 200), (100, 150, 200))
    exif = img.getexif()
    # 271 = Make, 272 = Model
    exif[271] = "TestCam"
    exif[272] = "Model X1"

    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif)

    report = extract_exif_metadata(buf.getvalue())
    assert report["has_exif"] is True
    assert report["camera"]["make"] == "TestCam"
    assert report["camera"]["model"] == "Model X1"


def test_im03_handles_missing_exif_cleanly() -> None:
    png_bytes = _make_image_bytes(fmt="PNG", mode="RGB")
    report = extract_exif_metadata(png_bytes)

    assert report["has_exif"] is False
    assert report["camera"]["make"] is None
    assert report["camera"]["model"] is None
    assert report["capture_settings"]["focal_length_mm"] is None


# --- IM-07: Deterministic 64-Bit pHash (< 50 ms) ---


def test_im07_deterministic_64bit_phash_under_50ms() -> None:
    img_bytes = _make_image_bytes(fmt="PNG", mode="RGB", size=(512, 512), draw_shape=True)

    _ = compute_phash(img_bytes)

    first = compute_phash(img_bytes)
    second = compute_phash(img_bytes)

    assert first["bit_length"] == 64
    assert len(first["phash_hex"]) == 16
    assert first["phash_hex"] == second["phash_hex"]
    assert first["within_50ms"] is True
    assert phash_hamming_distance(first["phash_hex"], second["phash_hex"]) == 0


# --- Sprint 2: IM-04 EXIF Software Anomaly Detection ---


@pytest.mark.parametrize(
    ("payload", "expected_severity"),
    [
        ({"Software": "Adobe Photoshop 2026 (Windows)"}, "medium"),
        ({"ProcessingSoftware": "GIMP 2.10.38"}, "medium"),
        ({"Software": "Midjourney v6.1"}, "high"),
        ({"raw_tags": {"Software": "ComfyUI / Stable Diffusion XL"}}, "high"),
    ],
)
def test_im04_flags_editors_and_ai_signatures(
    payload: dict, expected_severity: str
) -> None:
    result = detect_exif_software_anomaly(payload)

    assert result["flagged"] is True
    assert result["severity"] == expected_severity
    assert len(result["matched_tags"]) >= 1
    assert "FLAGGED" in result["summary"]


def test_im04_clean_and_missing_exif_not_flagged() -> None:
    clean = detect_exif_software_anomaly({"camera": {"make": "Canon", "model": "EOS R6"}})
    empty = detect_exif_software_anomaly(None)

    assert clean["flagged"] is False
    assert clean["severity"] == "none"
    assert clean["matched_tags"] == []

    assert empty["flagged"] is False
    assert empty["severity"] == "none"


# --- Sprint 2: IM-05 EXIF Timestamp Consistency ---


def test_im05_flags_backdated_original_and_large_drift() -> None:
    payload = {
        "DateTimeOriginal": "2026:12:15 10:00:00",
        "ModifyDate": "2026:12:10 08:00:00",
    }
    result = check_exif_timestamp_consistency(payload, drift_threshold_hours=24.0)
    codes = {w["code"] for w in result["warnings"]}

    assert result["consistent"] is False
    assert "ORIGINAL_AFTER_MODIFY" in codes
    assert "LARGE_TIMESTAMP_DRIFT" in codes


def test_im05_consistent_timestamps_and_missing_data_pass() -> None:
    ok = check_exif_timestamp_consistency(
        {
            "DateTimeOriginal": "2026:12:15 10:00:00",
            "CreateDate": "2026:12:15 10:00:05",
            "ModifyDate": "2026:12:15 10:02:00",
        }
    )
    missing = check_exif_timestamp_consistency({})

    assert ok["consistent"] is True
    assert ok["warnings"] == []
    assert missing["consistent"] is True


# --- Sprint 2: IM-09 Public URL Media Extraction ---


def test_im09_rejects_non_http_scheme() -> None:
    with pytest.raises(UrlMediaError) as exc_info:
        extract_media_from_url("file:///etc/passwd")

    assert exc_info.value.status_code == 422


def test_im09_extracts_direct_image_and_og_image() -> None:
    png_bytes = _make_image_bytes(fmt="PNG", mode="RGB", size=(128, 128))

    def fake_fetch(url: str, timeout_seconds: float = 10.0, max_bytes: int = 10 * 1024 * 1024):
        if url == "https://example.com/photo.png":
            return png_bytes, "image/png", url
        if url == "https://example.com/article":
            html = b'<html><head><meta property="og:image" content="/assets/hero.png"></head></html>'
            return html, "text/html", url
        if url == "https://example.com/assets/hero.png":
            return png_bytes, "image/png", url
        raise AssertionError(f"Unexpected URL: {url}")

    with patch("app.im_09_url_media._fetch_bytes", side_effect=fake_fetch):
        direct = extract_media_from_url("https://example.com/photo.png")
        from_html = extract_media_from_url("https://example.com/article")

    assert direct["extraction_method"] == "direct_image"
    assert direct["image_bytes"] == png_bytes

    assert from_html["extraction_method"] == "html_meta_or_img"
    assert from_html["resolved_image_url"] == "https://example.com/assets/hero.png"
    assert from_html["image_bytes"] == png_bytes


# --- Sprint 2: VF-01 Error Level Analysis (ELA) ---


def test_vf01_computes_ela_residuals_and_png_preview() -> None:
    raw_jpg = _make_image_bytes(fmt="JPEG", mode="RGB", size=(200, 150), draw_shape=True)
    result = compute_ela_residuals(raw_jpg, quality=90)

    assert result["quality"] == 90
    assert result["width"] == 200
    assert result["height"] == 150
    assert isinstance(result["normalized_residual_rgb"], np.ndarray)
    assert result["normalized_residual_rgb"].shape == (150, 200, 3)
    assert result["residual_stats"]["mean_error"] >= 0.0
    assert result["residual_stats"]["max_error"] >= result["residual_stats"]["mean_error"]
    assert result["residual_png_bytes"].startswith(b"\x89PNG")


def test_vf01_rejects_empty_bytes_and_invalid_quality() -> None:
    with pytest.raises(ValueError):
        compute_ela_residuals(b"")

    raw_png = _make_image_bytes(fmt="PNG", mode="RGB")
    with pytest.raises(ValueError):
        compute_ela_residuals(raw_png, quality=150)

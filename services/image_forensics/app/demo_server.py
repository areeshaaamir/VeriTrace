from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from app.im_01_validation import ImageValidationError, validate_image_payload
from app.im_02_normalization import normalize_for_inference
from app.im_03_exif import extract_exif_metadata
from app.im_04_exif_anamoly import detect_exif_software_anomaly
from app.im_05_timestamp_check import check_exif_timestamp_consistency
from app.im_07_phash import compute_phash, phash_hamming_distance
from app.im_09_url_media import UrlMediaError, extract_media_from_url
from app.vf_01_ela import compute_ela_residuals

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "templates" / "inspector.html"

app = FastAPI(title="VeriTrace Image Forensics Inspector", version="0.2.0")


@app.get("/", response_class=HTMLResponse)
def get_inspector() -> HTMLResponse:
    return HTMLResponse(TEMPLATE_PATH.read_text(encoding="utf-8"))


@app.post("/forensics/inspect")
async def inspect_image(
    file: UploadFile | None = File(default=None),
    source_url: str = Form(default=""),
    content_type_override: str = Form(default=""),
    ela_quality: int = Form(default=90),
    compare_file: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    url_meta: dict[str, Any] | None = None
    raw_bytes: bytes = b""
    effective_content_type = (content_type_override or "").strip()

    # Optional IM-09: Public URL media extraction
    if source_url.strip():
        try:
            extracted = extract_media_from_url(source_url.strip())
            raw_bytes = extracted["image_bytes"]
            if not effective_content_type:
                effective_content_type = extracted.get("content_type") or ""
            url_meta = {
                "source_url": extracted["source_url"],
                "resolved_image_url": extracted["resolved_image_url"],
                "extraction_method": extracted["extraction_method"],
                "content_type": extracted.get("content_type"),
            }
        except UrlMediaError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"module": "IM-09", "message": str(exc)},
            ) from exc
    elif file is not None:
        raw_bytes = await file.read()
        if not effective_content_type:
            effective_content_type = file.content_type or ""
    else:
        raise HTTPException(
            status_code=422,
            detail={"module": "IM-01", "message": "Provide an image file or a public URL."},
        )

    # IM-01: Validation & HTTP 422
    try:
        validation = validate_image_payload(raw_bytes, content_type=effective_content_type or None)
    except ImageValidationError as exc:
        raise HTTPException(
            status_code=getattr(exc, "status_code", 422),
            detail={"module": "IM-01", "message": str(exc)},
        ) from exc

    # IM-02: Normalization (preserves original bytes)
    normalized = normalize_for_inference(raw_bytes, target_size=(224, 224))
    preserved_bytes = normalized.get("original_bytes", raw_bytes)

    # IM-03: EXIF Extraction
    exif_report = extract_exif_metadata(preserved_bytes)

    # IM-04 & IM-05: EXIF Software Anomaly + Timestamp Consistency
    software_anomaly = detect_exif_software_anomaly(exif_report)
    timestamp_check = check_exif_timestamp_consistency(exif_report)

    # IM-07: Deterministic 64-bit pHash (< 50 ms)
    phash_report = compute_phash(preserved_bytes)

    # Optional second image comparison for Hamming distance
    comparison: dict[str, Any] | None = None
    if compare_file is not None:
        comp_bytes = await compare_file.read()
        if comp_bytes:
            try:
                validate_image_payload(comp_bytes, content_type=compare_file.content_type or None)
                comp_phash = compute_phash(comp_bytes)
                dist = phash_hamming_distance(phash_report["phash_hex"], comp_phash["phash_hex"])
                comparison = {
                    "filename": compare_file.filename,
                    "phash_hex": comp_phash["phash_hex"],
                    "hamming_distance": dist,
                    "near_duplicate": dist <= 8,
                }
            except ImageValidationError as exc:
                comparison = {"filename": compare_file.filename, "error": str(exc)}

    # VF-01: Error Level Analysis residuals from preserved original bytes
    ela = compute_ela_residuals(preserved_bytes, quality=ela_quality)

    return {
        "input_name": file.filename if file else source_url.strip(),
        "url_extraction": url_meta,
        "im_01_validation": validation,
        "im_02_normalization": {
            "mode": normalized.get("mode"),
            "normalized_size": normalized.get("normalized_size"),
            "original_bytes_preserved": preserved_bytes == raw_bytes,
            "original_size_bytes": len(preserved_bytes),
        },
        "im_03_exif": exif_report,
        "im_04_exif_anomaly": software_anomaly,
        "im_05_timestamp_check": timestamp_check,
        "im_07_phash": phash_report,
        "phash_comparison": comparison,
        "vf_01_ela": {
            "quality": ela["quality"],
            "width": ela["width"],
            "height": ela["height"],
            "residual_stats": ela["residual_stats"],
            "residual_png_base64": base64.b64encode(ela["residual_png_bytes"]).decode("ascii"),
        },
        "original_image_base64": base64.b64encode(preserved_bytes).decode("ascii"),
        "original_mime": effective_content_type or "image/jpeg",
    }

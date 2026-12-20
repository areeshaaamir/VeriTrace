from __future__ import annotations

import re
from typing import Any

# Normalized signatures for post-processing tools, editors, and AI generators.
DEFAULT_SOFTWARE_SIGNATURES: tuple[str, ...] = (
    "adobe photoshop",
    "photoshop",
    "lightroom",
    "gimp",
    "affinity photo",
    "affinity",
    "pixelmator",
    "paint.net",
    "snapseed",
    "canva",
    "midjourney",
    "dall-e",
    "dalle",
    "stable diffusion",
    "firefly",
    "comfyui",
    "automatic1111",
    "bing image creator",
    "imagen",
)

AI_SIGNATURES: tuple[str, ...] = (
    "midjourney",
    "dall-e",
    "dalle",
    "stable diffusion",
    "firefly",
    "comfyui",
    "automatic1111",
    "bing image creator",
    "imagen",
)

# Tag keys that may appear in raw EXIF dicts or normalized IM-03 reports.
SOFTWARE_TAG_KEYS: tuple[str, ...] = (
    "Software",
    "software",
    "ProcessingSoftware",
    "processing_software",
    "processingSoftware",
)


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _collect_software_entries(exif_payload: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Extract (tag_name, raw_value) pairs from EXIF or IM-03 report dicts."""
    if not exif_payload or not isinstance(exif_payload, dict):
        return []

    entries: list[tuple[str, str]] = []

    # Support nested IM-03-style structures if passed directly.
    sources: list[tuple[str, Any]] = []
    for container_key in ("raw_tags", "tags", "exif", "metadata", "camera"):
        container = exif_payload.get(container_key)
        if isinstance(container, dict):
            for k, v in container.items():
                sources.append((str(k), v))

    # Also inspect top-level keys.
    for k, v in exif_payload.items():
        sources.append((str(k), v))

    seen: set[tuple[str, str]] = set()
    for key, value in sources:
        if key not in SOFTWARE_TAG_KEYS:
            continue
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        canonical_tag = "ProcessingSoftware" if "process" in key.lower() else "Software"
        pair = (canonical_tag, text)
        if pair not in seen:
            seen.add(pair)
            entries.append(pair)

    return entries


def detect_exif_software_anomaly(
    exif_payload: dict[str, Any] | None,
    extra_signatures: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Flag editing or AI post-processing signatures in EXIF Software tags."""
    signatures = list(DEFAULT_SOFTWARE_SIGNATURES)
    if extra_signatures:
        for sig in extra_signatures:
            cleaned = _normalize_text(str(sig))
            if cleaned and cleaned not in signatures:
                signatures.append(cleaned)

    entries = _collect_software_entries(exif_payload)
    matches: list[dict[str, str]] = []

    for tag, raw_value in entries:
        normalized_val = _normalize_text(raw_value)
        for sig in signatures:
            if sig in normalized_val:
                matches.append(
                    {
                        "tag": tag,
                        "value": raw_value,
                        "matched_signature": sig,
                    }
                )

    flagged = len(matches) > 0
    matched_sigs_lower = {m["matched_signature"] for m in matches}

    if not flagged:
        severity = "none"
        summary = "No post-processing or AI software signatures detected in EXIF."
    elif matched_sigs_lower & set(AI_SIGNATURES):
        severity = "high"
        tags_str = ", ".join(sorted({f"{m['tag']}: {m['value']}" for m in matches}))
        summary = f"FLAGGED (AI/Editor): {tags_str}"
    else:
        severity = "medium"
        tags_str = ", ".join(sorted({f"{m['tag']}: {m['value']}" for m in matches}))
        summary = f"FLAGGED (Post-processing): {tags_str}"

    return {
        "flagged": flagged,
        "severity": severity,
        "matched_tags": matches,
        "checked_tags": [{"tag": t, "value": v} for t, v in entries],
        "summary": summary,
    }

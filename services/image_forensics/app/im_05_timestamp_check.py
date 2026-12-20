from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

TIMESTAMP_FORMATS: tuple[str, ...] = (
    "%Y:%m:%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S%z",
)

ORIGINAL_KEYS: tuple[str, ...] = (
    "DateTimeOriginal",
    "date_time_original",
    "datetime_original",
)

DIGITIZED_KEYS: tuple[str, ...] = (
    "CreateDate",
    "DateTimeDigitized",
    "create_date",
    "datetime_digitized",
)

MODIFY_KEYS: tuple[str, ...] = (
    "ModifyDate",
    "DateTime",
    "FileModifyDate",
    "modify_date",
    "file_modify_date",
)


def _parse_timestamp(raw_value: Any) -> datetime | None:
    """Parse EXIF or ISO timestamp strings into a comparable datetime."""
    if raw_value is None:
        return None
    if isinstance(raw_value, datetime):
        dt = raw_value
    else:
        text = str(raw_value).strip()
        if not text:
            return None
        # Handle trailing 'Z' for ISO strings.
        if text.endswith("Z"):
            text = text[:-1] + "+0000"
        dt = None
        for fmt in TIMESTAMP_FORMATS:
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            try:
                dt = datetime.fromisoformat(text)
            except ValueError:
                return None

    # Normalize naive timestamps to UTC for uniform comparison.
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_first_key(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    sources: list[dict[str, Any]] = [payload]
    for container_key in ("raw_tags", "tags", "exif", "metadata", "timestamps"):
        nested = payload.get(container_key)
        if isinstance(nested, dict):
            sources.append(nested)

    for src in sources:
        for key in keys:
            if key in src and src[key] not in (None, ""):
                return str(src[key]).strip()
    return None


def check_exif_timestamp_consistency(
    timestamp_payload: dict[str, Any] | None,
    drift_threshold_hours: float = 24.0,
) -> dict[str, Any]:
    """Check EXIF capture, digitization, and modification timestamps for anomalies."""
    if not timestamp_payload or not isinstance(timestamp_payload, dict):
        return {
            "consistent": True,
            "warnings": [],
            "parsed": {},
            "summary": "No timestamp metadata available for consistency check.",
        }

    raw_original = _extract_first_key(timestamp_payload, ORIGINAL_KEYS)
    raw_digitized = _extract_first_key(timestamp_payload, DIGITIZED_KEYS)
    raw_modify = _extract_first_key(timestamp_payload, MODIFY_KEYS)

    dt_original = _parse_timestamp(raw_original)
    dt_digitized = _parse_timestamp(raw_digitized)
    dt_modify = _parse_timestamp(raw_modify)

    warnings: list[dict[str, str]] = []

    if dt_original and dt_modify and dt_original > dt_modify:
        warnings.append(
            {
                "code": "ORIGINAL_AFTER_MODIFY",
                "detail": "DateTimeOriginal is later than ModifyDate (possible backdating or re-saving).",
            }
        )

    if dt_original and dt_digitized and dt_original > dt_digitized:
        warnings.append(
            {
                "code": "ORIGINAL_AFTER_DIGITIZED",
                "detail": "DateTimeOriginal is later than CreateDate/DateTimeDigitized.",
            }
        )

    if dt_original and dt_modify:
        drift = abs(dt_modify - dt_original)
        if drift > timedelta(hours=drift_threshold_hours):
            warnings.append(
                {
                    "code": "LARGE_TIMESTAMP_DRIFT",
                    "detail": f"Drift between original and modify timestamps is {drift}.",
                }
            )

    consistent = len(warnings) == 0
    if consistent:
        summary = "EXIF timestamps are consistent."
    else:
        codes = ", ".join(w["code"] for w in warnings)
        summary = f"TIMESTAMP WARNING ({codes})"

    return {
        "consistent": consistent,
        "warnings": warnings,
        "parsed": {
            "original": dt_original.isoformat() if dt_original else None,
            "digitized": dt_digitized.isoformat() if dt_digitized else None,
            "modify": dt_modify.isoformat() if dt_modify else None,
        },
        "summary": summary,
    }

from __future__ import annotations

from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen


class UrlMediaError(ValueError):
    """Raised when a URL fails safety checks or media extraction."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


class _MediaTagParser(HTMLParser):
    """Extract OpenGraph/Twitter meta images and fallback <img> candidates."""

    def __init__(self) -> None:
        super().__init__()
        self.meta_images: list[str] = []
        self.img_tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs if k}
        if tag.lower() == "meta":
            key = (attr_map.get("property") or attr_map.get("name") or "").lower()
            content = attr_map.get("content", "")
            if key in {"og:image", "og:image:url", "twitter:image", "twitter:image:src"} and content:
                self.meta_images.append(content)
        elif tag.lower() == "img":
            src = attr_map.get("src") or attr_map.get("data-src") or ""
            if src and not src.startswith("data:"):
                self.img_tags.append(src)


def _validate_http_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise UrlMediaError("Only HTTP and HTTPS URLs are allowed.", status_code=422)
    return cleaned


def _fetch_bytes(
    url: str,
    timeout_seconds: float = 10.0,
    max_bytes: int = 10 * 1024 * 1024,
) -> tuple[bytes, str, str]:
    req = Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "image/*,text/html;q=0.9,*/*;q=0.5",
        },
    )
    try:
        with urlopen(req, timeout=timeout_seconds) as resp:
            final_url = resp.geturl() or url
            _validate_http_url(final_url)
            content_type = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise UrlMediaError("Remote media exceeds maximum allowed size.", status_code=422)
            return data, content_type, final_url
    except HTTPError as exc:
        status = 502 if exc.code >= 500 else 422
        raise UrlMediaError(
            f"Remote server rejected request (HTTP {exc.code}).",
            status_code=status,
        ) from exc
    except URLError as exc:
        raise UrlMediaError(f"Could not reach remote URL: {exc.reason}", status_code=422) from exc
    except TimeoutError as exc:
        raise UrlMediaError("Remote URL request timed out.", status_code=422) from exc


def extract_media_from_url(
    source_url: str,
    timeout_seconds: float = 10.0,
    max_bytes: int = 10 * 1024 * 1024,
) -> dict[str, Any]:
    """Fetch a public URL, extract primary image if HTML, and return raw bytes."""
    validated_url = _validate_http_url(source_url)
    payload, content_type, final_url = _fetch_bytes(
        validated_url,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
    )

    if content_type.startswith("image/"):
        return {
            "source_url": source_url,
            "resolved_image_url": final_url,
            "content_type": content_type,
            "extraction_method": "direct_image",
            "image_bytes": payload,
        }

    if "html" in content_type or payload.lstrip().startswith((b"<!DOCTYPE", b"<html", b"<HTML")):
        parser = _MediaTagParser()
        parser.feed(payload.decode("utf-8", errors="ignore"))
        candidates = parser.meta_images + parser.img_tags
        for candidate in candidates:
            resolved = urljoin(final_url, candidate)
            try:
                _validate_http_url(resolved)
                img_bytes, img_ct, img_final_url = _fetch_bytes(
                    resolved,
                    timeout_seconds=timeout_seconds,
                    max_bytes=max_bytes,
                )
            except UrlMediaError:
                continue
            if img_ct.startswith("image/") or not img_ct:
                return {
                    "source_url": source_url,
                    "resolved_image_url": img_final_url,
                    "content_type": img_ct or "application/octet-stream",
                    "extraction_method": "html_meta_or_img",
                    "image_bytes": img_bytes,
                }

        raise UrlMediaError("No valid image URL found in webpage metadata or tags.", status_code=422)

    raise UrlMediaError(f"Unsupported content type from URL: {content_type or 'unknown'}", status_code=422)

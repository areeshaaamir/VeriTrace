from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from bs4 import BeautifulSoup
import feedparser


_REMOVABLE_TAGS = (
    "script",
    "style",
    "noscript",
    "nav",
    "footer",
    "header",
    "aside",
    "iframe",
    "form",
    "button",
    "svg",
)

_BOILERPLATE_LINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:read more|continue reading|learn more|click here(?:\s+to\s+read\s+more)?)\s*[.…»>]*$", re.IGNORECASE),
    re.compile(r"^(?:subscribe|sign up)\s+(?:to|for)\s+(?:our|the)\s+newsletter.*$", re.IGNORECASE),
    re.compile(r"^(?:advertisement|sponsored(?:\s+content)?|promoted)\s*$", re.IGNORECASE),
    re.compile(r"^(?:share\s+this(?:\s+article|\s+story)?|follow\s+us\s+on\b.*)$", re.IGNORECASE),
    re.compile(r"^(?:skip\s+to\s+(?:main\s+)?content|back\s+to\s+top|all\s+rights\s+reserved\.?)$", re.IGNORECASE),
    re.compile(r"^(?:menu|search|log\s*in|sign\s*in|register|home\s*\|.*)$", re.IGNORECASE),
    re.compile(r"^the\s+post\s+.+?\s+appeared\s+first\s+on\s+.+\.?$", re.IGNORECASE),
)

_INLINE_BOILERPLATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\s*\[(?:…|\.{3}|read\s+more)\]\s*$", re.IGNORECASE),
    re.compile(r"\s*(?:Read more|Continue reading)\s*[»….]*\s*$", re.IGNORECASE),
)

_TRACKING_QUERY_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "ref",
        "referrer",
        "source",
    }
)


@dataclass(frozen=True, slots=True)
class ParsedArticle:
    """Normalized article record extracted from an RSS/Atom entry."""

    headline: str
    body_text: str
    publisher: str
    source_url: str
    published_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_BLOCK_TAGS = (
    "p",
    "div",
    "br",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "article",
    "section",
    "tr",
    "hr",
)


def clean_html_text(raw_html: str | None) -> str:
    """
    Strip malformed HTML markup, non-content tags, and boilerplate navigation
    strings, returning clean normalized plain text.
    """
    if not raw_html or not isinstance(raw_html, str):
        return ""

    # Unescape once before parsing in case RSS XML double-encoded HTML entities
    unescaped = html.unescape(raw_html)
    soup = BeautifulSoup(unescaped, "html.parser")

    for tag_name in _REMOVABLE_TAGS:
        for tag in soup.find_all(tag_name):
            tag.decompose()

    # Insert newlines only around block-level tags so inline tags (<b>, <em>, <a>) stay inline
    for block_tag in soup.find_all(_BLOCK_TAGS):
        block_tag.append("\n")

    raw_text = soup.get_text()
    raw_text = html.unescape(raw_text)

    cleaned_lines: list[str] = []
    for line in raw_text.splitlines():
        normalized_line = re.sub(r"[ \t\xa0]+", " ", line).strip()
        if not normalized_line:
            continue

        if any(pattern.match(normalized_line) for pattern in _BOILERPLATE_LINE_PATTERNS):
            continue

        for inline_pattern in _INLINE_BOILERPLATE_PATTERNS:
            normalized_line = inline_pattern.sub("", normalized_line).strip()

        if normalized_line:
            cleaned_lines.append(normalized_line)

    return "\n".join(cleaned_lines)


def canonicalize_url(raw_url: str | None) -> str:
    """Normalize a canonical HTTP(S) URL by stripping fragments and tracking parameters."""
    if not raw_url or not isinstance(raw_url, str):
        return ""

    trimmed = raw_url.strip()
    if not trimmed:
        return ""

    parsed = urlparse(trimmed)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return trimmed

    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
    ]

    normalized_path = parsed.path or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            normalized_path,
            parsed.params,
            urlencode(filtered_query, doseq=True),
            "",  # drop fragment
        )
    )


def to_iso8601_timestamp(value: Any) -> str | None:
    """
    Convert an RSS/Atom timestamp (struct_time, datetime, RFC 2822, or ISO-8601)
    into a UTC ISO-8601 string ending in 'Z'. Returns None if unparseable.
    """
    if value is None:
        return None

    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    # feedparser provides 9-tuple time.struct_time in *_parsed fields
    if hasattr(value, "tm_year") and hasattr(value, "tm_sec"):
        dt = datetime(
            value.tm_year,
            value.tm_mon,
            value.tm_mday,
            value.tm_hour,
            value.tm_min,
            value.tm_sec,
            tzinfo=timezone.utc,
        )
        return dt.isoformat().replace("+00:00", "Z")

    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None

        # Try ISO-8601 first
        try:
            iso_candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
            dt = datetime.fromisoformat(iso_candidate)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except ValueError:
            pass

        # Fall back to RFC 2822 (common in RSS 2.0 pubDate)
        try:
            dt = parsedate_to_datetime(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except (TypeError, ValueError):
            return None

    return None


def _extract_entry_body(entry: dict[str, Any]) -> str:
    """Select the richest available HTML/text body field from an RSS/Atom entry."""
    content_list = entry.get("content")
    if isinstance(content_list, list) and content_list:
        candidates = [
            clean_html_text(item.get("value", ""))
            for item in content_list
            if isinstance(item, dict)
        ]
        best = max(candidates, key=len, default="")
        if best:
            return best

    for key in ("summary", "description"):
        cleaned = clean_html_text(entry.get(key))
        if cleaned:
            return cleaned

    return ""


def _extract_publisher(
    entry: dict[str, Any],
    feed_title: str | None,
    source_url: str,
    default_publisher: str | None,
) -> str:
    """Resolve a clean publisher identifier from entry metadata, feed title, or URL host."""
    source = entry.get("source")
    if isinstance(source, dict) and source.get("title"):
        cleaned = clean_html_text(str(source["title"]))
        if cleaned:
            return cleaned

    for candidate in (feed_title, default_publisher, entry.get("author")):
        if candidate:
            cleaned = clean_html_text(str(candidate))
            if cleaned:
                return cleaned

    if source_url:
        host = urlparse(source_url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        if host:
            return host

    return "unknown"


def parse_rss_entry(
    entry: dict[str, Any],
    feed_title: str | None = None,
    default_publisher: str | None = None,
) -> ParsedArticle:
    """Parse a single RSS/Atom entry mapping into a clean `ParsedArticle`."""
    headline = clean_html_text(entry.get("title"))
    body_text = _extract_entry_body(entry)
    raw_url = entry.get("link") or entry.get("id") or ""
    source_url = canonicalize_url(str(raw_url))
    publisher = _extract_publisher(entry, feed_title, source_url, default_publisher)

    published_at = None
    for ts_key in ("published_parsed", "updated_parsed", "published", "updated"):
        if entry.get(ts_key) is not None:
            published_at = to_iso8601_timestamp(entry.get(ts_key))
            if published_at is not None:
                break

    return ParsedArticle(
        headline=headline,
        body_text=body_text,
        publisher=publisher,
        source_url=source_url,
        published_at=published_at,
    )


def parse_rss_feed(
    xml_content: str | bytes,
    default_publisher: str | None = None,
) -> list[ParsedArticle]:
    """
    Parse an RSS 2.0 or Atom feed payload and return a list of `ParsedArticle`
    records with clean text, canonical URLs, publisher names, and ISO-8601 timestamps.
    """
    if not xml_content:
        return []

    parsed = feedparser.parse(xml_content)
    feed_meta = parsed.get("feed") or {}
    feed_title = feed_meta.get("title")

    articles: list[ParsedArticle] = []
    for entry in parsed.get("entries", []):
        article = parse_rss_entry(
            entry,
            feed_title=feed_title,
            default_publisher=default_publisher,
        )
        if article.headline or article.body_text:
            articles.append(article)

    return articles

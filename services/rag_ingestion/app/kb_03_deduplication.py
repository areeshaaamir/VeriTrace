from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
import hashlib
import logging
import re
from typing import Any, Literal

from app.kb_02_rss_parser import ParsedArticle, canonicalize_url


logger = logging.getLogger("veritrace.rag_ingestion.kb_03")

DuplicateReason = Literal["url", "content_hash"] | None


def normalize_text_for_hash(text: str | None) -> str:
    """Collapse whitespace and lowercase text for deterministic SHA-256 hashing."""
    if not text or not isinstance(text, str):
        return ""
    return re.sub(r"\s+", " ", text).strip().lower()


def compute_content_hash(body_text: str | None, headline: str | None = None) -> str:
    """
    Compute a deterministic lowercase SHA-256 hex digest for article text.

    Prefers normalized `body_text` so identical syndicated wire stories with
    different headlines still match; falls back to `headline` if body is empty.
    Returns an empty string when both are empty.
    """
    normalized = normalize_text_for_hash(body_text) or normalize_text_for_hash(headline)
    if not normalized:
        return ""
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class IndexedArticleRecord:
    """Stored article record with canonical URL, SHA-256 hash, and original metadata."""

    canonical_url: str
    content_hash: str
    article: ParsedArticle

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_url": self.canonical_url,
            "content_hash": self.content_hash,
            "article": asdict(self.article),
        }


@dataclass(frozen=True, slots=True)
class DeduplicationResult:
    """Outcome of checking or ingesting a single article."""

    is_duplicate: bool
    reason: DuplicateReason
    canonical_url: str
    content_hash: str
    record: IndexedArticleRecord
    skipped_article: ParsedArticle | None = None


@dataclass(frozen=True, slots=True)
class DeduplicationBatchResult:
    """Outcome of deduplicating a batch of incoming articles."""

    unique_records: list[IndexedArticleRecord]
    duplicates: list[DeduplicationResult]
    total_received: int

    @property
    def unique_count(self) -> int:
        return len(self.unique_records)

    @property
    def duplicate_count(self) -> int:
        return len(self.duplicates)


class ArticleDeduplicator:
    """
    Deduplicates incoming `ParsedArticle` records against existing records using
    both canonical URLs and SHA-256 content hashes while preserving original
    publication metadata on duplicate hits.
    """

    def __init__(
        self,
        existing_records: Sequence[IndexedArticleRecord | ParsedArticle] | None = None,
        log: logging.Logger | None = None,
    ) -> None:
        self._log = log or logger
        self._by_url: dict[str, IndexedArticleRecord] = {}
        self._by_hash: dict[str, IndexedArticleRecord] = {}
        self._records: list[IndexedArticleRecord] = []

        if existing_records:
            self.seed(existing_records)

    @property
    def records(self) -> list[IndexedArticleRecord]:
        """Return all indexed unique records in insertion order."""
        return list(self._records)

    @property
    def known_urls(self) -> frozenset[str]:
        return frozenset(self._by_url.keys())

    @property
    def known_hashes(self) -> frozenset[str]:
        return frozenset(self._by_hash.keys())

    def get_by_url(self, url: str) -> IndexedArticleRecord | None:
        canonical = canonicalize_url(url)
        return self._by_url.get(canonical) if canonical else None

    def get_by_hash(self, content_hash: str) -> IndexedArticleRecord | None:
        normalized = content_hash.strip().lower() if isinstance(content_hash, str) else ""
        return self._by_hash.get(normalized) if normalized else None

    def _build_record(self, item: IndexedArticleRecord | ParsedArticle) -> IndexedArticleRecord:
        if isinstance(item, IndexedArticleRecord):
            canonical_url = canonicalize_url(item.canonical_url or item.article.source_url)
            content_hash = (
                item.content_hash.strip().lower()
                if item.content_hash
                else compute_content_hash(item.article.body_text, item.article.headline)
            )
            return IndexedArticleRecord(
                canonical_url=canonical_url,
                content_hash=content_hash,
                article=item.article,
            )

        canonical_url = canonicalize_url(item.source_url)
        content_hash = compute_content_hash(item.body_text, item.headline)
        return IndexedArticleRecord(
            canonical_url=canonical_url,
            content_hash=content_hash,
            article=item,
        )

    def _store(self, record: IndexedArticleRecord) -> None:
        self._records.append(record)
        if record.canonical_url:
            self._by_url[record.canonical_url] = record
        if record.content_hash:
            self._by_hash[record.content_hash] = record

    def seed(self, records: Sequence[IndexedArticleRecord | ParsedArticle]) -> int:
        """Load pre-existing records into the deduplication index; returns count added."""
        added = 0
        for item in records:
            candidate = self._build_record(item)
            if candidate.canonical_url and candidate.canonical_url in self._by_url:
                continue
            if candidate.content_hash and candidate.content_hash in self._by_hash:
                continue
            self._store(candidate)
            added += 1
        return added

    def check(self, article: ParsedArticle) -> DeduplicationResult:
        """
        Check whether `article` duplicates an existing record by canonical URL
        or SHA-256 content hash without mutating the index.
        """
        canonical_url = canonicalize_url(article.source_url)
        content_hash = compute_content_hash(article.body_text, article.headline)

        if canonical_url and canonical_url in self._by_url:
            return DeduplicationResult(
                is_duplicate=True,
                reason="url",
                canonical_url=canonical_url,
                content_hash=content_hash,
                record=self._by_url[canonical_url],
                skipped_article=article,
            )

        if content_hash and content_hash in self._by_hash:
            return DeduplicationResult(
                is_duplicate=True,
                reason="content_hash",
                canonical_url=canonical_url,
                content_hash=content_hash,
                record=self._by_hash[content_hash],
                skipped_article=article,
            )

        candidate = IndexedArticleRecord(
            canonical_url=canonical_url,
            content_hash=content_hash,
            article=article,
        )
        return DeduplicationResult(
            is_duplicate=False,
            reason=None,
            canonical_url=canonical_url,
            content_hash=content_hash,
            record=candidate,
            skipped_article=None,
        )

    def ingest(self, article: ParsedArticle) -> DeduplicationResult:
        """
        Check and register an incoming article. Duplicates are skipped and the
        existing record (with original publication metadata) is returned.
        """
        result = self.check(article)
        if result.is_duplicate:
            self._log.info(
                "Skipping duplicate article (reason=%s, incoming_url=%s, original_publisher=%s, original_published_at=%s)",
                result.reason,
                result.canonical_url,
                result.record.article.publisher,
                result.record.article.published_at,
            )
            return result

        self._store(result.record)
        return result

    def deduplicate_batch(
        self,
        articles: Sequence[ParsedArticle],
    ) -> DeduplicationBatchResult:
        """Deduplicate a batch of incoming articles in order."""
        unique_records: list[IndexedArticleRecord] = []
        duplicates: list[DeduplicationResult] = []

        for article in articles:
            result = self.ingest(article)
            if result.is_duplicate:
                duplicates.append(result)
            else:
                unique_records.append(result.record)

        return DeduplicationBatchResult(
            unique_records=unique_records,
            duplicates=duplicates,
            total_received=len(articles),
        )


def deduplicate_articles(
    articles: Sequence[ParsedArticle],
    existing_records: Sequence[IndexedArticleRecord | ParsedArticle] | None = None,
) -> DeduplicationBatchResult:
    """Convenience helper to deduplicate incoming articles against existing records."""
    deduplicator = ArticleDeduplicator(existing_records=existing_records)
    return deduplicator.deduplicate_batch(articles)

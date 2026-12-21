import logging
import pytest

from app.kb_02_rss_parser import ParsedArticle
from app.kb_03_deduplication import (
    ArticleDeduplicator,
    compute_content_hash,
    deduplicate_articles,
)


def _article(
    headline: str = "Original Headline",
    body_text: str = "Verified forensic report confirms satellite image timeline.",
    publisher: str = "Reuters Wire",
    source_url: str = "https://www.reuters.com/world/report-1",
    published_at: str | None = "2026-12-01T10:00:00Z",
) -> ParsedArticle:
    return ParsedArticle(
        headline=headline,
        body_text=body_text,
        publisher=publisher,
        source_url=source_url,
        published_at=published_at,
    )


def test_kb03_deduplicates_by_canonical_url_and_preserves_original_metadata(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="veritrace.rag_ingestion.kb_03")

    original = _article()
    duplicate = _article(
        headline="Updated Headline Copy",
        body_text="Slightly revised summary text for the same URL.",
        publisher="Mirror Outlet",
        source_url="HTTPS://www.reuters.com/world/report-1?utm_source=rss&fbclid=abc123#top",
        published_at="2026-12-02T12:00:00Z",
    )

    deduplicator = ArticleDeduplicator(existing_records=[original])
    result = deduplicator.ingest(duplicate)

    assert result.is_duplicate is True
    assert result.reason == "url"
    assert result.canonical_url == "https://www.reuters.com/world/report-1"
    assert result.skipped_article == duplicate

    # Original publication metadata must remain preserved untouched
    assert result.record.article == original
    assert result.record.article.publisher == "Reuters Wire"
    assert result.record.article.published_at == "2026-12-01T10:00:00Z"
    assert len(deduplicator.records) == 1
    assert any("reason=url" in rec.message for rec in caplog.records)


def test_kb03_deduplicates_syndicated_wire_story_by_sha256_content_hash() -> None:
    original = _article(
        headline="AP Exclusive: Bridge Inspection Completed",
        body_text="Engineers completed the structural inspection on Monday.\nTraffic resumed safely.",
        publisher="Associated Press",
        source_url="https://apnews.com/article/bridge-inspection",
        published_at="2026-12-01T08:15:00Z",
    )
    syndicated_copy = _article(
        headline="Local Paper: Bridge Reopens After Check",
        body_text="  engineers completed the structural inspection on Monday.   Traffic resumed safely.  ",
        publisher="Local Daily",
        source_url="https://localdaily.example.com/news/reprint-99",
        published_at="2026-12-01T14:40:00Z",
    )

    expected_hash = compute_content_hash(original.body_text)
    assert len(expected_hash) == 64
    assert compute_content_hash(syndicated_copy.body_text) == expected_hash

    deduplicator = ArticleDeduplicator(existing_records=[original])
    result = deduplicator.ingest(syndicated_copy)

    assert result.is_duplicate is True
    assert result.reason == "content_hash"
    assert result.content_hash == expected_hash
    assert result.record.article == original
    assert result.record.article.publisher == "Associated Press"
    assert result.record.article.published_at == "2026-12-01T08:15:00Z"
    assert result.record.canonical_url == "https://apnews.com/article/bridge-inspection"
    assert len(deduplicator.records) == 1


def test_kb03_deduplicate_batch_filters_duplicates_and_keeps_unique_records() -> None:
    existing = _article(
        source_url="https://wire.example.com/story-1",
        body_text="First verified wire story.",
        publisher="Wire Origin",
        published_at="2026-12-01T06:00:00Z",
    )
    incoming = [
        _article(
            source_url="https://wire.example.com/story-1?utm_medium=email",
            body_text="Different teaser text.",
            publisher="Re-publisher A",
            published_at="2026-12-01T09:00:00Z",
        ),
        _article(
            source_url="https://partner.example.com/reprint-story-1",
            body_text="First verified wire story.",
            publisher="Re-publisher B",
            published_at="2026-12-01T11:00:00Z",
        ),
        _article(
            source_url="https://wire.example.com/story-2",
            body_text="Brand new investigative report.",
            publisher="Wire Origin",
            published_at="2026-12-02T07:00:00Z",
        ),
        _article(
            source_url="https://mirror.example.com/story-2",
            body_text="Brand new investigative report.",
            publisher="Mirror C",
            published_at="2026-12-02T09:30:00Z",
        ),
    ]

    batch = deduplicate_articles(incoming, existing_records=[existing])

    assert batch.total_received == 4
    assert batch.unique_count == 1
    assert batch.duplicate_count == 3
    assert batch.unique_records[0].canonical_url == "https://wire.example.com/story-2"
    assert [dup.reason for dup in batch.duplicates] == ["url", "content_hash", "content_hash"]
    assert batch.duplicates[0].record.article.publisher == "Wire Origin"
    assert batch.duplicates[1].record.article.publisher == "Wire Origin"
    assert batch.duplicates[2].record.article.published_at == "2026-12-02T07:00:00Z"


def test_kb03_check_does_not_mutate_index_and_handles_empty_body() -> None:
    deduplicator = ArticleDeduplicator()
    headline_only = _article(
        headline="Breaking Alert Only",
        body_text="",
        source_url="https://alerts.example.com/1",
    )

    first_check = deduplicator.check(headline_only)
    assert first_check.is_duplicate is False
    assert first_check.content_hash == compute_content_hash("", "Breaking Alert Only")
    assert len(deduplicator.records) == 0

    deduplicator.ingest(headline_only)
    second_check = deduplicator.check(headline_only)
    assert second_check.is_duplicate is True

    # Two distinct URLs with completely empty headline & body must not falsely collide on hash
    empty_a = _article(headline="", body_text="", source_url="https://example.com/empty-a")
    empty_b = _article(headline="", body_text="", source_url="https://example.com/empty-b")
    res = deduplicator.deduplicate_batch([empty_a, empty_b])
    assert res.unique_count == 2
    assert res.duplicate_count == 0

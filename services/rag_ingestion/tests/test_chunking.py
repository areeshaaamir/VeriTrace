import pytest

from app.kb_02_rss_parser import ParsedArticle
from app.kb_04_chunking import (
    chunk_article,
    chunk_articles,
    count_tokens,
    split_sentences,
)


def _sample_article(body_text: str, url: str = "https://news.example.org/story-42") -> ParsedArticle:
    return ParsedArticle(
        headline="Forensic Timeline Confirmed",
        body_text=body_text,
        publisher="VeriTrace Daily",
        source_url=url,
        published_at="2026-12-20T12:00:00Z",
    )


def test_kb04_splits_long_article_into_sentence_aligned_overlapping_chunks() -> None:
    sentences = [
        "Investigators reviewed the original satellite imagery carefully.",
        "Cloud cover remained below five percent across the region.",
        "Independent analysts verified every shadow angle using sun charts.",
        "Local witnesses reported seeing the convoy around noon.",
        "Final verification confirmed the photograph date and location.",
    ]
    article = _sample_article(" ".join(sentences))

    chunks = chunk_article(article, max_tokens=20, overlap_tokens=10)

    assert len(chunks) >= 3
    for idx, chunk in enumerate(chunks):
        assert chunk.chunk_index == idx
        assert chunk.total_chunks == len(chunks)
        assert chunk.chunk_id == f"https://news.example.org/story-42#chunk-{idx}"
        assert chunk.token_count <= 20
        assert chunk.token_count == count_tokens(chunk.text)
        # Every chunk retains its parent article metadata
        assert chunk.source_url == "https://news.example.org/story-42"
        assert chunk.headline == "Forensic Timeline Confirmed"
        assert chunk.publisher == "VeriTrace Daily"
        assert chunk.published_at == "2026-12-20T12:00:00Z"
        # Sentence-aligned boundary check
        assert chunk.text.endswith(".")

    # Consecutive chunks share an overlapping trailing sentence
    assert sentences[1] in chunks[0].text
    assert sentences[1] in chunks[1].text


def test_kb04_preserves_short_article_as_single_chunk() -> None:
    article = _sample_article("Short factual report verified by two newsrooms.")

    chunks = chunk_article(article, max_tokens=50, overlap_tokens=10)

    assert len(chunks) == 1
    assert chunks[0].chunk_index == 0
    assert chunks[0].total_chunks == 1
    assert chunks[0].text == article.body_text
    assert chunks[0].source_url == article.source_url
    assert chunks[0].publisher == article.publisher


def test_kb04_sentence_splitter_handles_abbreviations_and_decimals() -> None:
    text = (
        "Dr. Smith from the U.S. agency measured 3.14 seconds of delay. "
        "The report was published in Jan. 2026 by the board. "
        "Subsequent audits confirmed those figures!"
    )

    sentences = split_sentences(text)

    assert len(sentences) == 3
    assert sentences[0] == "Dr. Smith from the U.S. agency measured 3.14 seconds of delay."
    assert sentences[1] == "The report was published in Jan. 2026 by the board."
    assert sentences[2] == "Subsequent audits confirmed those figures!"


def test_kb04_handles_oversized_sentence_and_batch_and_validation() -> None:
    long_sentence = " ".join(f"word{i}" for i in range(25)) + "."
    article = _sample_article(long_sentence)

    chunks = chunk_article(article, max_tokens=10, overlap_tokens=3)

    assert len(chunks) >= 3
    assert all(chunk.token_count <= 10 for chunk in chunks)
    assert all(chunk.headline == article.headline for chunk in chunks)
    # Word overlap exists between consecutive oversized segments
    prev_tail = set(chunks[0].text.split()[-3:])
    next_head = set(chunks[1].text.split()[:3])
    assert prev_tail == next_head

    # Batch helper skips empty body articles cleanly
    empty_article = _sample_article("   ", url="https://news.example.org/empty")
    batched = chunk_articles([article, empty_article], max_tokens=10, overlap_tokens=3)
    assert len(batched) == len(chunks)

    with pytest.raises(ValueError):
        chunk_article(article, max_tokens=0, overlap_tokens=0)
    with pytest.raises(ValueError):
        chunk_article(article, max_tokens=10, overlap_tokens=-1)
    with pytest.raises(ValueError):
        chunk_article(article, max_tokens=10, overlap_tokens=10)

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
import hashlib
import re
from typing import Any

from app.kb_02_rss_parser import ParsedArticle


# Fits comfortably inside all-MiniLM-L6-v2's 256-wordpiece context window
DEFAULT_MAX_TOKENS = 200
DEFAULT_OVERLAP_TOKENS = 40

TokenCounter = Callable[[str], int]

_COMMON_ABBREVIATIONS = frozenset(
    {
        "mr",
        "mrs",
        "ms",
        "dr",
        "prof",
        "sr",
        "jr",
        "st",
        "vs",
        "etc",
        "inc",
        "ltd",
        "corp",
        "gov",
        "sen",
        "rep",
        "gen",
        "col",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    }
)

_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?])(?:[\"'”’)\]]*)\s+(?=[A-Z0-9\"'“‘(\[])")


@dataclass(frozen=True, slots=True)
class ArticleChunk:
    """Overlapping passage chunk retaining its parent article's metadata."""

    chunk_id: str
    chunk_index: int
    total_chunks: int
    text: str
    token_count: int
    source_url: str
    headline: str
    publisher: str
    published_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def count_tokens(text: str) -> int:
    """Count whitespace-delimited tokens in text."""
    if not text or not isinstance(text, str):
        return 0
    return len(text.split())


def _ends_with_abbreviation(segment: str) -> bool:
    """Return True if a candidate sentence ends with a common abbreviation or initial."""
    stripped = segment.rstrip("\"'”’)] ")
    if not stripped.endswith("."):
        return False

    last_word = stripped.rsplit(None, 1)[-1].lstrip("\"'“‘([")
    bare = last_word.rstrip(".")
    if not bare:
        return False

    # Dotted acronyms such as "U.S." or single-letter initials such as "J."
    if len(bare) == 1 or ("." in bare and all(len(part) <= 2 for part in bare.split("."))):
        return True

    return bare.lower() in _COMMON_ABBREVIATIONS


def split_sentences(text: str) -> list[str]:
    """
    Split article text into clean, ordered sentences without breaking common
    abbreviations, dotted acronyms, or decimal numbers.
    """
    if not text or not isinstance(text, str):
        return []

    sentences: list[str] = []
    for paragraph in re.split(r"\n+", text):
        cleaned = re.sub(r"\s+", " ", paragraph).strip()
        if not cleaned:
            continue

        raw_parts = _SENTENCE_BOUNDARY_RE.split(cleaned)
        buffer = ""
        for part in raw_parts:
            part = part.strip()
            if not part:
                continue

            if buffer:
                buffer = f"{buffer} {part}"
            else:
                buffer = part

            if not _ends_with_abbreviation(buffer):
                sentences.append(buffer)
                buffer = ""

        if buffer:
            sentences.append(buffer)

    return sentences


def _split_oversized_sentence(
    sentence: str,
    max_tokens: int,
    overlap_tokens: int,
    counter: TokenCounter,
) -> list[str]:
    """Split a single sentence exceeding `max_tokens` into overlapping word windows."""
    words = sentence.split()
    if not words:
        return []

    segments: list[str] = []
    start = 0
    while start < len(words):
        end = start + 1
        while end <= len(words) and counter(" ".join(words[start:end])) <= max_tokens:
            end += 1

        # Guarantee at least one word per segment even if a single word exceeds max_tokens
        stop = max(start + 1, end - 1)
        segments.append(" ".join(words[start:stop]))

        if stop >= len(words):
            break

        if overlap_tokens > 0:
            next_start = stop
            while (
                next_start > start + 1
                and counter(" ".join(words[next_start - 1 : stop])) <= overlap_tokens
            ):
                next_start -= 1
            start = next_start
        else:
            start = stop

    return segments


def _select_overlap_sentences(
    chunk_sentences: list[str],
    overlap_tokens: int,
    counter: TokenCounter,
) -> list[str]:
    """Keep trailing whole sentences from a chunk up to `overlap_tokens` tokens."""
    if overlap_tokens <= 0 or not chunk_sentences:
        return []

    selected: list[str] = []
    for sentence in reversed(chunk_sentences):
        candidate = [sentence, *selected]
        if counter(" ".join(candidate)) <= overlap_tokens:
            selected = candidate
        else:
            break

    # Ensure we never carry over the entire chunk, which would stall forward progress
    if len(selected) == len(chunk_sentences):
        selected = selected[1:]

    return selected


def _build_chunk_id(article: ParsedArticle, chunk_index: int) -> str:
    if article.source_url:
        return f"{article.source_url}#chunk-{chunk_index}"
    seed = f"{article.publisher}|{article.headline}|{article.published_at or ''}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    return f"{digest}#chunk-{chunk_index}"


def chunk_article(
    article: ParsedArticle,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
    token_counter: TokenCounter | None = None,
) -> list[ArticleChunk]:
    """
    Segment a `ParsedArticle` into sentence-aligned overlapping passage chunks.

    Every emitted `ArticleChunk` preserves its parent article's `source_url`,
    `headline`, `publisher`, and `published_at` metadata.
    """
    if max_tokens <= 0:
        raise ValueError("max_tokens must be a positive integer.")
    if overlap_tokens < 0:
        raise ValueError("overlap_tokens cannot be negative.")
    if overlap_tokens >= max_tokens:
        raise ValueError("overlap_tokens must be smaller than max_tokens.")

    body = (article.body_text or "").strip()
    if not body:
        return []

    counter = token_counter or count_tokens
    normalized_body = re.sub(r"\s+", " ", body).strip()

    raw_chunks: list[str] = []
    if counter(normalized_body) <= max_tokens:
        raw_chunks.append(normalized_body)
    else:
        sentences = split_sentences(body)
        expanded_units: list[str] = []
        for sentence in sentences:
            if counter(sentence) > max_tokens:
                expanded_units.extend(
                    _split_oversized_sentence(sentence, max_tokens, overlap_tokens, counter)
                )
            else:
                expanded_units.append(sentence)

        current_sentences: list[str] = []
        for unit in expanded_units:
            candidate_text = " ".join([*current_sentences, unit])
            if current_sentences and counter(candidate_text) > max_tokens:
                raw_chunks.append(" ".join(current_sentences))
                overlap = _select_overlap_sentences(current_sentences, overlap_tokens, counter)
                # Ensure adding the next unit still fits after overlap carryover
                while overlap and counter(" ".join([*overlap, unit])) > max_tokens:
                    overlap = overlap[1:]
                current_sentences = [*overlap, unit]
            else:
                current_sentences.append(unit)

        if current_sentences:
            raw_chunks.append(" ".join(current_sentences))

    total = len(raw_chunks)
    return [
        ArticleChunk(
            chunk_id=_build_chunk_id(article, idx),
            chunk_index=idx,
            total_chunks=total,
            text=chunk_text,
            token_count=counter(chunk_text),
            source_url=article.source_url,
            headline=article.headline,
            publisher=article.publisher,
            published_at=article.published_at,
        )
        for idx, chunk_text in enumerate(raw_chunks)
    ]


def chunk_articles(
    articles: Sequence[ParsedArticle],
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
    token_counter: TokenCounter | None = None,
) -> list[ArticleChunk]:
    """Chunk a batch of `ParsedArticle` records into overlapping `ArticleChunk` passages."""
    chunks: list[ArticleChunk] = []
    for article in articles:
        chunks.extend(
            chunk_article(
                article,
                max_tokens=max_tokens,
                overlap_tokens=overlap_tokens,
                token_counter=token_counter,
            )
        )
    return chunks

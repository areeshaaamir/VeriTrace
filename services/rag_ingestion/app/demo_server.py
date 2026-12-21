from __future__ import annotations

import hashlib
from pathlib import Path
import re
import time
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
import numpy as np
from pydantic import BaseModel, Field

from app.kb_01_scheduler import FeedSource, TrustedRssScheduler
from app.kb_02_rss_parser import parse_rss_entry
from app.kb_03_deduplication import ArticleDeduplicator
from app.kb_04_chunking import chunk_article
from app.kb_05_embeddings import DEFAULT_MODEL_NAME, EMBEDDING_DIM, PassageEmbeddingEncoder
from app.kb_06_faiss_index import FaissVectorStore


BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "templates" / "rag_dashboard.html"

SAMPLE_RSS_URL = "https://wire.veritrace.demo/rss.xml"
SAMPLE_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>VeriTrace Trusted Wire</title>
    <link>https://wire.veritrace.demo</link>
    <description>Sample curated feed for live KB-01 through KB-06 demonstration</description>
    <item>
      <title><![CDATA[Satellite Imagery Confirms <b>Flood Timeline</b>]]></title>
      <link>https://www.reuters.demo/world/flood-timeline?utm_source=rss&amp;fbclid=track99#hero</link>
      <pubDate>Mon, 21 Dec 2026 08:30:00 +0000</pubDate>
      <description><![CDATA[
        <nav>Home | World | Tech | Search</nav>
        <p>Investigators reviewed high-resolution satellite imagery collected over the river basin. Cloud cover stayed below five percent during the morning overpass. Independent analysts confirmed every shadow angle using solar elevation charts. The verified timeline matches official emergency dispatch logs! Read more...</p>
        <script>trackImpression('ad-01');</script>
        <aside>Subscribe to our newsletter</aside>
        <footer>All rights reserved.</footer>
      ]]></description>
    </item>
    <item>
      <title><![CDATA[Bridge Structural Inspection Completed Safely]]></title>
      <link>https://apnews.demo/article/bridge-inspection?utm_medium=wire</link>
      <pubDate>Mon, 21 Dec 2026 09:15:00 +0000</pubDate>
      <description><![CDATA[
        <header>Skip to main content</header>
        <p>Civil engineers completed the scheduled inspection of the north suspension bridge on Monday. Ultrasonic sensors found zero fractures across all primary steel cables. Traffic lanes reopened ahead of schedule after city officials signed the safety clearance. [Read more]</p>
        <p>Advertisement</p>
      ]]></description>
    </item>
    <item>
      <title><![CDATA[Satellite Flood Timeline Update (Duplicate URL)]]></title>
      <link>https://www.reuters.demo/world/flood-timeline?utm_campaign=newsletter</link>
      <pubDate>Mon, 21 Dec 2026 11:00:00 +0000</pubDate>
      <description><![CDATA[
        <p>Updated teaser copy pointing to the exact same canonical article URL.</p>
      ]]></description>
    </item>
    <item>
      <title><![CDATA[Local Paper Reprint: Bridge Reopens After Inspection]]></title>
      <link>https://localdaily.demo/news/reprint-bridge-2026</link>
      <pubDate>Mon, 21 Dec 2026 12:45:00 +0000</pubDate>
      <description><![CDATA[
        <p>Civil engineers completed the scheduled inspection of the north suspension bridge on Monday. Ultrasonic sensors found zero fractures across all primary steel cables. Traffic lanes reopened ahead of schedule after city officials signed the safety clearance.</p>
        <p>Share this article</p>
      ]]></description>
    </item>
    <item>
      <title><![CDATA[Solar Grid Storage Hits Record Capacity]]></title>
      <link>https://energy.demo/reports/solar-grid-record?ref=homepage</link>
      <pubDate>Mon, 21 Dec 2026 14:10:00 +0000</pubDate>
      <description><![CDATA[
        <p>Grid operators added twelve gigawatts of battery storage during the final quarter. Peak evening electricity prices dropped sharply across three coastal provinces. Engineers noted that automated inverter controls stabilized frequency during rapid cloud transitions.</p>
      ]]></description>
    </item>
  </channel>
</rss>
"""


class _OfflineFeatureHashingModel:
    """
    Fast deterministic 384-d encoder for offline classroom demos when
    HuggingFace weights are not cached locally. Uses signed token hashing so
    shared keywords still rank relevant articles at the top via cosine score.
    """

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def _embed_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        # Unigrams + bigrams capture lexical and short-phrase relevance offline
        features = list(tokens) + [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            weight = 1.5 if "_" in feat else 1.0
            vec[idx] += sign * weight
        return vec

    def encode(
        self,
        sentences: list[str],
        batch_size: int = 32,
        convert_to_numpy: bool = True,
        normalize_embeddings: bool = True,
        show_progress_bar: bool = False,
    ) -> np.ndarray:
        return np.vstack([self._embed_one(text) for text in sentences]).astype(np.float32)


def _is_minilm_cached() -> bool:
    cache_root = Path.home() / ".cache" / "huggingface" / "hub"
    if not cache_root.exists():
        return False
    return any("all-MiniLM-L6-v2" in p.name for p in cache_root.iterdir())


class _PipelineState:
    def __init__(self) -> None:
        self.reset()
        self._offline_encoder = PassageEmbeddingEncoder(
            model_name="offline-feature-hash-384",
            batch_size=32,
            model=_OfflineFeatureHashingModel(EMBEDDING_DIM),
        )
        self._minilm_encoder: PassageEmbeddingEncoder | None = None
        self.last_encoder_mode: str = "offline_demo"

    def reset(self) -> None:
        self.deduplicator = ArticleDeduplicator()
        self.vector_store = FaissVectorStore(dimension=EMBEDDING_DIM)
        self.cycle_history: list[dict[str, Any]] = []

    def get_encoder(self, mode: Literal["offline_demo", "minilm"]) -> PassageEmbeddingEncoder:
        self.last_encoder_mode = mode
        if mode == "minilm":
            if self._minilm_encoder is None:
                self._minilm_encoder = PassageEmbeddingEncoder(
                    model_name=DEFAULT_MODEL_NAME,
                    batch_size=32,
                )
            return self._minilm_encoder
        return self._offline_encoder


state = _PipelineState()

app = FastAPI(title="VeriTrace RAG Vector Ingestion Studio", version="0.1.0")


class IngestRequest(BaseModel):
    source_type: Literal["sample", "xml", "url"] = "sample"
    rss_xml: str = ""
    feed_url: str = ""
    feed_name: str = "Custom RSS Feed"
    max_tokens: int = Field(default=25, ge=10, le=512)
    overlap_tokens: int = Field(default=10, ge=0, le=200)
    encoder_mode: Literal["offline_demo", "minilm"] = "offline_demo"


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)
    encoder_mode: Literal["offline_demo", "minilm"] = "offline_demo"


@app.get("/", response_class=HTMLResponse)
def get_dashboard() -> HTMLResponse:
    return HTMLResponse(TEMPLATE_PATH.read_text(encoding="utf-8"))


@app.get("/api/sample-xml")
def get_sample_xml() -> dict[str, str]:
    return {"rss_xml": SAMPLE_RSS_XML, "feed_url": SAMPLE_RSS_URL}


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    recent = [
        {
            "vector_id": vid,
            "metadata": state.vector_store.get_metadata(vid),
        }
        for vid in range(state.vector_store.vector_count)
    ]
    return {
        "vector_count": state.vector_store.vector_count,
        "metadata_count": state.vector_store.metadata_count,
        "is_synced": state.vector_store.is_synced,
        "dimension": state.vector_store.dimension,
        "dedup_urls_count": len(state.deduplicator.known_urls),
        "dedup_hashes_count": len(state.deduplicator.known_hashes),
        "cycle_history": state.cycle_history,
        "records": recent,
        "default_model": DEFAULT_MODEL_NAME,
        "minilm_cached": _is_minilm_cached(),
        "last_encoder_mode": state.last_encoder_mode,
    }


@app.post("/api/reset")
def reset_pipeline() -> dict[str, Any]:
    state.reset()
    return {"ok": True, "vector_count": 0, "metadata_count": 0, "is_synced": True}


@app.post("/api/pipeline/ingest")
async def run_pipeline(req: IngestRequest) -> dict[str, Any]:
    if req.overlap_tokens >= req.max_tokens:
        raise HTTPException(
            status_code=422,
            detail="overlap_tokens must be smaller than max_tokens.",
        )

    # --- KB-01: Poll RSS feed ---
    captured_raw: list[tuple[FeedSource, dict[str, Any]]] = []

    if req.source_type == "sample":
        feed = FeedSource(url=SAMPLE_RSS_URL, name="VeriTrace Trusted Wire")
        scheduler = TrustedRssScheduler(
            feeds=[feed],
            interval_seconds=300.0,
            fetcher=lambda _url: SAMPLE_RSS_XML,
            on_new_items=lambda f, items: captured_raw.extend((f, item) for item in items),
        )
    elif req.source_type == "xml":
        if not req.rss_xml.strip():
            raise HTTPException(status_code=422, detail="Please paste valid RSS/Atom XML.")
        feed = FeedSource(url="inline://pasted-rss", name=req.feed_name or "Pasted Feed")
        scheduler = TrustedRssScheduler(
            feeds=[feed],
            interval_seconds=300.0,
            fetcher=lambda _url: req.rss_xml,
            on_new_items=lambda f, items: captured_raw.extend((f, item) for item in items),
        )
    else:
        url = req.feed_url.strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="Enter a valid http:// or https:// RSS URL.")
        feed = FeedSource(url=url, name=req.feed_name or url)
        scheduler = TrustedRssScheduler(
            feeds=[feed],
            interval_seconds=300.0,
            on_new_items=lambda f, items: captured_raw.extend((f, item) for item in items),
        )

    poll_report = await scheduler.poll_once()
    kb01_payload = {
        "timestamp": poll_report.timestamp,
        "feeds_polled": poll_report.feeds_polled,
        "new_items_count": poll_report.new_items_count,
        "failed_feeds": poll_report.failed_feeds,
    }
    state.cycle_history.append(kb01_payload)

    if poll_report.failed_feeds and not captured_raw:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch RSS feed: {poll_report.failed_feeds}",
        )

    # --- KB-02: Parse RSS entries & strip HTML/boilerplate ---
    parsed_articles = []
    kb02_payload: list[dict[str, Any]] = []
    for src_feed, raw_entry in captured_raw:
        article = parse_rss_entry(raw_entry, feed_title=src_feed.name)
        parsed_articles.append(article)

        raw_html_preview = ""
        content_list = raw_entry.get("content")
        if isinstance(content_list, list) and content_list and isinstance(content_list[0], dict):
            raw_html_preview = str(content_list[0].get("value", ""))
        else:
            raw_html_preview = str(raw_entry.get("summary") or raw_entry.get("description") or "")

        kb02_payload.append(
            {
                **article.to_dict(),
                "raw_html_preview": raw_html_preview.strip()[:420],
            }
        )

    # --- KB-03: Deduplicate by canonical URL & SHA-256 content hash ---
    dedup_batch = state.deduplicator.deduplicate_batch(parsed_articles)
    kb03_items: list[dict[str, Any]] = []
    for rec in dedup_batch.unique_records:
        kb03_items.append(
            {
                "status": "UNIQUE",
                "reason": None,
                "canonical_url": rec.canonical_url,
                "content_hash": rec.content_hash,
                "incoming_headline": rec.article.headline,
                "incoming_publisher": rec.article.publisher,
                "preserved_publisher": rec.article.publisher,
                "preserved_published_at": rec.article.published_at,
                "preserved_url": rec.canonical_url,
            }
        )
    for dup in dedup_batch.duplicates:
        skipped = dup.skipped_article
        kb03_items.append(
            {
                "status": "SKIPPED",
                "reason": dup.reason,
                "canonical_url": dup.canonical_url,
                "content_hash": dup.content_hash,
                "incoming_headline": skipped.headline if skipped else "",
                "incoming_publisher": skipped.publisher if skipped else "",
                "preserved_publisher": dup.record.article.publisher,
                "preserved_published_at": dup.record.article.published_at,
                "preserved_url": dup.record.canonical_url,
            }
        )

    # --- KB-04: Chunk unique articles into overlapping sentence-aligned passages ---
    all_chunks = []
    for rec in dedup_batch.unique_records:
        all_chunks.extend(
            chunk_article(
                rec.article,
                max_tokens=req.max_tokens,
                overlap_tokens=req.overlap_tokens,
            )
        )
    kb04_payload = [chunk.to_dict() for chunk in all_chunks]

    # --- KB-05: Generate L2-normalized 384-d float32 embeddings ---
    encoder = state.get_encoder(req.encoder_mode)
    embed_start = time.perf_counter()
    if all_chunks:
        try:
            vectors = encoder.encode_passages([c.text for c in all_chunks])
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Embedding error in mode '{req.encoder_mode}': {exc}",
            ) from exc
    else:
        vectors = np.empty((0, EMBEDDING_DIM), dtype=np.float32)
    embed_ms = round((time.perf_counter() - embed_start) * 1000, 2)
    norms = (
        [round(float(np.linalg.norm(v)), 6) for v in vectors[:6]]
        if len(vectors) > 0
        else []
    )
    kb05_payload = {
        "encoder_mode": req.encoder_mode,
        "model_name": encoder.model_name,
        "vector_shape": list(vectors.shape),
        "dtype": str(vectors.dtype),
        "sample_l2_norms": norms,
        "elapsed_ms": embed_ms,
    }

    # --- KB-06: Atomic FAISS insertion with synchronized metadata ---
    metadata_records = [chunk.to_dict() for chunk in all_chunks]
    insert_result = state.vector_store.add(vectors, metadata_records)
    kb06_payload = {
        "assigned_ids": insert_result.assigned_ids,
        "inserted_count": insert_result.inserted_count,
        "total_vectors": insert_result.total_vectors,
        "total_metadata": insert_result.total_metadata,
        "is_synced": state.vector_store.is_synced,
    }

    return {
        "kb01": kb01_payload,
        "kb02": kb02_payload,
        "kb03": {
            "total_received": dedup_batch.total_received,
            "unique_count": dedup_batch.unique_count,
            "duplicate_count": dedup_batch.duplicate_count,
            "items": kb03_items,
        },
        "kb04": kb04_payload,
        "kb05": kb05_payload,
        "kb06": kb06_payload,
    }


@app.post("/api/search")
def search_vectors(req: SearchRequest) -> dict[str, Any]:
    if state.vector_store.vector_count == 0:
        return {"hits": [], "query": req.query, "total_indexed": 0}

    encoder = state.get_encoder(req.encoder_mode)
    query_vec = encoder.encode_passages([req.query.strip()])
    hits = state.vector_store.search(query_vec[0], top_k=req.top_k)

    return {
        "query": req.query,
        "encoder_mode": req.encoder_mode,
        "total_indexed": state.vector_store.vector_count,
        "is_synced": state.vector_store.is_synced,
        "hits": [hit.to_dict() for hit in hits],
    }

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
import inspect
import logging
from typing import Any

import feedparser
import httpx


DEFAULT_POLL_INTERVAL_SECONDS = 300.0
DEFAULT_REQUEST_TIMEOUT_SECONDS = 15.0

logger = logging.getLogger("veritrace.rag_ingestion.kb_01")


@dataclass(frozen=True, slots=True)
class FeedSource:
    """Configuration for a trusted RSS/Atom feed."""

    url: str
    name: str | None = None
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class PollCycleReport:
    """Summary of a single RSS polling cycle."""

    timestamp: str
    feeds_polled: int
    new_items_count: int
    failed_feeds: dict[str, str] = field(default_factory=dict)


FetcherFn = Callable[[str], str | bytes | Awaitable[str | bytes]]
NewItemsCallback = Callable[[FeedSource, list[dict[str, Any]]], Any]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _entry_key(entry: dict[str, Any], feed_url: str) -> str:
    """Build a stable deduplication key for an RSS/Atom entry."""
    identifier = entry.get("id") or entry.get("link") or entry.get("title") or ""
    return f"{feed_url}::{identifier}"


class TrustedRssScheduler:
    """
    Non-blocking asyncio background scheduler that polls active trusted RSS feeds
    at a configurable interval and logs new item counts and timestamps.
    """

    def __init__(
        self,
        feeds: Sequence[FeedSource],
        interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        fetcher: FetcherFn | None = None,
        on_new_items: NewItemsCallback | None = None,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
        log: logging.Logger | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be greater than 0.")
        if request_timeout <= 0:
            raise ValueError("request_timeout must be greater than 0.")

        self.feeds = list(feeds)
        self.interval_seconds = interval_seconds
        self.request_timeout = request_timeout
        self._fetcher = fetcher
        self._on_new_items = on_new_items
        self._log = log or logger

        self._seen_keys: set[str] = set()
        self._stop_event: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None
        self.cycle_history: list[PollCycleReport] = []

    @property
    def active_feeds(self) -> list[FeedSource]:
        """Return only feeds marked enabled=True."""
        return [feed for feed in self.feeds if feed.enabled]

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def _fetch_feed_xml(self, url: str) -> str | bytes:
        if self._fetcher is not None:
            result = self._fetcher(url)
            if inspect.isawaitable(result):
                return await result
            return result

        async with httpx.AsyncClient(timeout=self.request_timeout, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.content

    async def _poll_single_feed(self, feed: FeedSource) -> list[dict[str, Any]]:
        payload = await self._fetch_feed_xml(feed.url)
        parsed = await asyncio.to_thread(feedparser.parse, payload)

        new_entries: list[dict[str, Any]] = []
        for entry in parsed.get("entries", []):
            key = _entry_key(entry, feed.url)
            if key not in self._seen_keys:
                self._seen_keys.add(key)
                new_entries.append(dict(entry))

        if new_entries and self._on_new_items is not None:
            cb_result = self._on_new_items(feed, new_entries)
            if inspect.isawaitable(cb_result):
                await cb_result

        return new_entries

    async def poll_once(self) -> PollCycleReport:
        """
        Poll all active RSS feeds concurrently without blocking the event loop,
        recording and logging new item counts and UTC ISO-8601 timestamp.
        """
        active = self.active_feeds
        timestamp = _utc_now_iso()

        if not active:
            report = PollCycleReport(
                timestamp=timestamp,
                feeds_polled=0,
                new_items_count=0,
            )
            self.cycle_history.append(report)
            self._log.info(
                "RSS poll cycle completed at %s: feeds_polled=0 new_items=0",
                timestamp,
            )
            return report

        results = await asyncio.gather(
            *(self._poll_single_feed(feed) for feed in active),
            return_exceptions=True,
        )

        new_items_count = 0
        failed_feeds: dict[str, str] = {}

        for feed, outcome in zip(active, results):
            if isinstance(outcome, Exception):
                failed_feeds[feed.url] = str(outcome)
                self._log.warning(
                    "RSS feed poll failed at %s for %s: %s",
                    timestamp,
                    feed.url,
                    outcome,
                )
            else:
                new_items_count += len(outcome)

        report = PollCycleReport(
            timestamp=timestamp,
            feeds_polled=len(active),
            new_items_count=new_items_count,
            failed_feeds=failed_feeds,
        )
        self.cycle_history.append(report)

        self._log.info(
            "RSS poll cycle completed at %s: feeds_polled=%d new_items=%d failed=%d",
            report.timestamp,
            report.feeds_polled,
            report.new_items_count,
            len(report.failed_feeds),
        )
        return report

    async def _run_loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            await self.poll_once()
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.interval_seconds,
                )
            except asyncio.TimeoutError:
                continue

    def start(self) -> asyncio.Task[None]:
        """Start the background polling loop on the active asyncio event loop."""
        if self.is_running:
            assert self._task is not None
            return self._task

        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_loop(), name="kb01-rss-scheduler")
        return self._task

    async def stop(self) -> None:
        """Signal the background scheduler to stop and await clean shutdown."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            await self._task
            self._task = None

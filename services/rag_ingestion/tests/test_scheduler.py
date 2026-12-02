import asyncio
import logging
import pytest

from app.kb_01_scheduler import FeedSource, TrustedRssScheduler


def _build_rss(items: list[tuple[str, str]]) -> str:
    item_xml = "\n".join(
        f"<item><title>{title}</title><link>{link}</link></item>"
        for title, link in items
    )
    return f"""<?xml version="1.0" encoding="UTF-8" ?>
    <rss version="2.0">
      <channel>
        <title>Trusted Feed</title>
        {item_xml}
      </channel>
    </rss>"""


def test_kb01_background_scheduler_polls_without_blocking_api_inference() -> None:
    async def scenario() -> None:
        feed_state = {
            "https://trusted.example.com/rss": [("Article 1", "https://trusted.example.com/1")],
        }

        async def slow_fetcher(url: str) -> str:
            # Simulate network I/O delay; must not block concurrent inference coroutines
            await asyncio.sleep(0.05)
            return _build_rss(feed_state[url])

        scheduler = TrustedRssScheduler(
            feeds=[
                FeedSource(url="https://trusted.example.com/rss", name="Trusted"),
                FeedSource(url="https://disabled.example.com/rss", name="Disabled", enabled=False),
            ],
            interval_seconds=0.05,
            fetcher=slow_fetcher,
        )

        inference_completed = False

        async def simulated_api_inference() -> str:
            nonlocal inference_completed
            await asyncio.sleep(0.01)
            inference_completed = True
            return "ok"

        scheduler.start()
        try:
            result = await asyncio.wait_for(simulated_api_inference(), timeout=0.04)
            assert result == "ok"
            assert inference_completed is True

            # Wait briefly so at least one polling cycle completes
            await asyncio.sleep(0.08)
        finally:
            await scheduler.stop()

        assert len(scheduler.cycle_history) >= 1
        assert scheduler.cycle_history[0].feeds_polled == 1
        assert scheduler.cycle_history[0].new_items_count == 1

    asyncio.run(scenario())


def test_kb01_logs_new_item_counts_and_timestamps_across_cycles(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="veritrace.rag_ingestion.kb_01")

    async def scenario() -> None:
        cycles = [
            [("Story A", "https://a.example/1"), ("Story B", "https://a.example/2")],
            [("Story A", "https://a.example/1"), ("Story B", "https://a.example/2"), ("Story C", "https://a.example/3")],
            [("Story A", "https://a.example/1"), ("Story B", "https://a.example/2"), ("Story C", "https://a.example/3")],
        ]
        call_idx = 0

        async def fetcher(url: str) -> str:
            nonlocal call_idx
            items = cycles[min(call_idx, len(cycles) - 1)]
            call_idx += 1
            return _build_rss(items)

        captured_batches: list[int] = []
        scheduler = TrustedRssScheduler(
            feeds=[FeedSource(url="https://a.example/rss", name="Feed A")],
            interval_seconds=10.0,
            fetcher=fetcher,
            on_new_items=lambda feed, items: captured_batches.append(len(items)),
        )

        r1 = await scheduler.poll_once()
        r2 = await scheduler.poll_once()
        r3 = await scheduler.poll_once()

        assert r1.new_items_count == 2
        assert r2.new_items_count == 1
        assert r3.new_items_count == 0
        assert captured_batches == [2, 1]
        assert r1.timestamp.endswith("Z")

    asyncio.run(scenario())

    info_messages = [rec.message for rec in caplog.records if rec.levelno == logging.INFO]
    assert len(info_messages) == 3
    assert "new_items=2" in info_messages[0]
    assert "new_items=1" in info_messages[1]
    assert "new_items=0" in info_messages[2]
    assert "Z:" in info_messages[0]


def test_kb01_isolates_feed_failures_and_validates_config() -> None:
    with pytest.raises(ValueError):
        TrustedRssScheduler(feeds=[], interval_seconds=0)

    async def scenario() -> None:
        async def fetcher(url: str) -> str:
            if "broken" in url:
                raise RuntimeError("connection timeout")
            return _build_rss([("Healthy Story", "https://ok.example/1")])

        scheduler = TrustedRssScheduler(
            feeds=[
                FeedSource(url="https://broken.example/rss"),
                FeedSource(url="https://ok.example/rss"),
            ],
            interval_seconds=60.0,
            fetcher=fetcher,
        )

        report = await scheduler.poll_once()
        assert report.feeds_polled == 2
        assert report.new_items_count == 1
        assert "https://broken.example/rss" in report.failed_feeds

    asyncio.run(scenario())

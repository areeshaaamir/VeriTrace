from app.kb_02_rss_parser import (
    canonicalize_url,
    clean_html_text,
    parse_rss_entry,
    parse_rss_feed,
    to_iso8601_timestamp,
)


SAMPLE_RSS_FEED = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0">
  <channel>
    <title>VeriTrace Daily Wire</title>
    <link>https://news.example.org</link>
    <description>Fact-checked reporting</description>
    <item>
      <title><![CDATA[Satellite Imagery &amp; Verification <b>Update</b>]]></title>
      <link>https://news.example.org/articles/satellite-update?utm_source=rss&amp;id=42#top</link>
      <pubDate>Tue, 02 Dec 2026 05:30:00 +0000</pubDate>
      <description><![CDATA[
        <nav>Home | World | Tech</nav>
        <p>First paragraph with <b>unclosed bold and <i>nested italics.</p>
        <p>Second paragraph with &nbsp; entities &amp; clean facts. Read more...</p>
        <script>alert('tracking');</script>
        <aside>Subscribe to our newsletter</aside>
        <footer>All rights reserved.</footer>
      ]]></description>
    </item>
  </channel>
</rss>
"""


def test_kb02_parses_rss_feed_and_extracts_all_required_fields() -> None:
    articles = parse_rss_feed(SAMPLE_RSS_FEED)

    assert len(articles) == 1
    article = articles[0]

    assert article.headline == "Satellite Imagery & Verification Update"
    assert article.publisher == "VeriTrace Daily Wire"
    assert article.source_url == "https://news.example.org/articles/satellite-update?id=42"
    assert article.published_at == "2026-12-02T05:30:00Z"
    assert "First paragraph with unclosed bold and nested italics." in article.body_text
    assert "Second paragraph with entities & clean facts." in article.body_text


def test_kb02_strips_malformed_html_and_boilerplate_navigation() -> None:
    dirty_html = """
    <header>Skip to main content</header>
    <nav>Menu</nav>
    <div>
      <p>Lead sentence with <strong>malformed <em>tags</p>
      <p>Advertisement</p>
      <p>Core factual reporting continues here. [Read more]</p>
      <p>Share this article</p>
      <p>The post Core Reporting appeared first on Example News.</p>
    </div>
    <style>.ad { display: none; }</style>
    """

    cleaned = clean_html_text(dirty_html)

    assert "Skip to main content" not in cleaned
    assert "Menu" not in cleaned
    assert "Advertisement" not in cleaned
    assert "Share this article" not in cleaned
    assert "appeared first on" not in cleaned
    assert "[Read more]" not in cleaned
    assert "display: none" not in cleaned
    assert "Lead sentence with malformed tags" in cleaned
    assert "Core factual reporting continues here." in cleaned


def test_kb02_canonicalizes_urls_and_converts_iso8601_timestamps() -> None:
    assert (
        canonicalize_url("HTTPS://Example.COM/news/story?utm_medium=feed&page=2&fbclid=xyz#sec")
        == "https://example.com/news/story?page=2"
    )
    assert to_iso8601_timestamp("2026-12-02T10:45:00+05:00") == "2026-12-02T05:45:00Z"
    assert to_iso8601_timestamp("Tue, 02 Dec 2026 05:30:00 GMT") == "2026-12-02T05:30:00Z"


def test_kb02_entry_prefers_richest_content_and_falls_back_to_host_publisher() -> None:
    entry = {
        "title": "Breaking Forensic Report",
        "link": "https://www.reuters.com/world/forensic-report?utm_campaign=rss",
        "summary": "<p>Short summary</p>",
        "content": [{"value": "<p>Full article body with verified details.</p><p>Continue reading...</p>"}],
        "updated": "2026-12-02T08:00:00Z",
    }

    article = parse_rss_entry(entry)

    assert article.headline == "Breaking Forensic Report"
    assert article.body_text == "Full article body with verified details."
    assert article.publisher == "reuters.com"
    assert article.source_url == "https://www.reuters.com/world/forensic-report"
    assert article.published_at == "2026-12-02T08:00:00Z"

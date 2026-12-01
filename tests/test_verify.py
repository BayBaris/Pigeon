from datetime import UTC, datetime

import httpx

from app.cli import render_report
from app.config import Source
from app.fetch.verify import verify_sources

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)

FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>
<item><title>Taze</title><link>https://example.com/1</link><pubDate>Wed, 02 Dec 2026 06:00:00 GMT</pubDate></item>
<item><title>Eski</title><link>https://example.com/2</link><pubDate>Fri, 27 Nov 2026 06:00:00 GMT</pubDate></item>
<item><title>Tarihsiz</title><link>https://example.com/3</link></item>
</channel></rss>"""


def source(source_id: str, enabled: bool = True) -> Source:
    return Source(id=source_id, name=source_id, url=f"https://{source_id}.example/feed", category="game", enabled=enabled)


def handler(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if host == "conditional.example":
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=FEED, headers={"ETag": '"v1"'})
    if host == "stubborn.example":
        return httpx.Response(200, content=FEED, headers={"ETag": '"v1"'})
    if host == "plain.example":
        return httpx.Response(200, content=FEED)
    if host == "moved.example":
        return httpx.Response(301, headers={"Location": "https://plain.example/feed"})
    return httpx.Response(503)


def run(*sources: Source):
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return verify_sources(sources, max_age_hours=36, timeout=5, client=client, now=NOW)


def testConditionalSupportIsProbed():
    reports = run(source("conditional"), source("stubborn"), source("plain"), source("down"))

    assert [r.conditional for r in reports] == ["supported", "ignored", "no_validators", "unknown"]


def testFreshnessIsCountedAgainstMaxAge():
    [report] = run(source("plain"))

    assert len(report.result.entries) == 3
    assert report.fresh == 1
    assert report.undated == 1
    assert report.newest == datetime(2026, 12, 2, 6, 0, tzinfo=UTC)


def testReportListsProblemsAsNotes():
    text = render_report(run(source("moved"), source("down"), source("plain", enabled=False)), 36)

    assert "https://moved.example/feed -> https://plain.example/feed" in text
    assert "down: HTTP 503" in text
    assert "plain (kapalı)" in text
    assert "2/3 kaynak çalışıyor." in text

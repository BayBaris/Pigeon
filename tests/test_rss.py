from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.config import Source
from app.fetch import rss
from app.fetch.rss import fetch_all, fetch_source, next_retry_delay
from app.store.db import Database, SourceState

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Example</title>
<item>
  <title>Yeni motor &lt;b&gt;s\xc3\xbcr\xc3\xbcm\xc3\xbc&lt;/b&gt;</title>
  <link>https://example.com/engine?utm_source=rss</link>
  <description>&lt;p&gt;Ayr\xc4\xb1nt\xc4\xb1lar&lt;/p&gt;&lt;script&gt;x()&lt;/script&gt;</description>
  <pubDate>Tue, 01 Dec 2026 08:00:00 +0300</pubDate>
</item>
<item>
  <title>Zararl\xc4\xb1 ba\xc4\x9flant\xc4\xb1</title>
  <link>javascript:alert(1)</link>
</item>
<item>
  <title>Gelecekten haber</title>
  <link>https://example.com/future</link>
  <pubDate>Fri, 01 Jan 2027 00:00:00 GMT</pubDate>
</item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Example</title>
<entry>
  <title>Atom haberi</title>
  <link href="https://example.com/atom"/>
  <id>urn:1</id>
  <updated>2026-12-01T10:00:00+03:00</updated>
  <content type="html">&lt;p&gt;G\xc3\xb6vde&lt;/p&gt;</content>
</entry>
</feed>"""


def source(source_id: str = "example", url: str = "https://example.com/feed", **fields) -> Source:
    return Source(id=source_id, name="Example", url=url, category="game", **fields)


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def serve(body: bytes, status: int = 200, **headers: str):
    return lambda request: httpx.Response(status, content=body, headers=headers)


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "pigeon.db") as database:
        yield database


def testRssEntriesAreCleaned():
    result = fetch_source(client(serve(RSS)), source(), SourceState("example"), now=NOW)

    assert result.status == "ok"
    assert result.skipped == 1
    first, future = result.entries
    assert first.title == "Yeni motor sürümü"
    assert first.canonical_url == "https://example.com/engine"
    assert first.excerpt == "Ayrıntılar"
    assert first.published_at == datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
    assert future.published_at == NOW


def testAtomContentIsUsedAsExcerpt():
    result = fetch_source(client(serve(ATOM)), source(), SourceState("example"), now=NOW)

    [entry] = result.entries
    assert entry.excerpt == "Gövde"
    assert entry.published_at == datetime(2026, 12, 1, 7, 0, tzinfo=UTC)


def testValidatorsAreRememberedAndSent():
    seen = []

    def handler(request):
        seen.append(request.headers)
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=RSS, headers={"ETag": '"v1"', "Last-Modified": "Tue, 01 Dec 2026 06:00:00 GMT"})

    http = client(handler)
    first = fetch_source(http, source(), SourceState("example"), now=NOW)
    second = fetch_source(http, source(), first.state, now=NOW + timedelta(hours=1))

    assert first.state.etag == '"v1"'
    assert seen[1]["if-modified-since"] == "Tue, 01 Dec 2026 06:00:00 GMT"
    assert second.status == "not_modified"
    assert second.entries == []
    assert second.state.etag == '"v1"'
    assert second.state.last_fetched_at == NOW + timedelta(hours=1)


def testSuccessResetsFailureCount():
    failing = SourceState("example", etag='"old"', consecutive_failures=3, last_error="HTTP 500")

    result = fetch_source(client(serve(RSS)), source(), failing, now=NOW)

    assert result.state.consecutive_failures == 0
    assert result.state.last_error is None


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (serve(b"", status=404), "HTTP 404"),
        (serve(b"<html><body>Merhaba</body></html>", **{"content-type": "text/html"}), "besleme"),
        (lambda request: (_ for _ in ()).throw(httpx.ConnectTimeout("t")), "zaman aşımı"),
        (lambda request: (_ for _ in ()).throw(httpx.ConnectError("c")), "bağlantı"),
    ],
)
def testFailureIsReportedNotRaised(handler, message):
    previous = SourceState("example", etag='"keep"', consecutive_failures=1)

    result = fetch_source(client(handler), source(), previous, now=NOW)

    assert result.status == "error"
    assert message in result.error
    assert result.state.consecutive_failures == 2
    assert result.state.etag == '"keep"'


def testOversizedFeedIsRejected(monkeypatch):
    monkeypatch.setattr(rss, "MAX_FEED_BYTES", 100)

    result = fetch_source(client(serve(RSS)), source(), SourceState("example"), now=NOW)

    assert result.error == "yanıt çok büyük"


def testRedirectTargetIsReported():
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(301, headers={"Location": "https://example.com/new"})
        return httpx.Response(200, content=RSS)

    result = fetch_source(client(handler), source(url="https://example.com/old"), SourceState("example"), now=NOW)

    assert result.final_url == "https://example.com/new"


def testOneBrokenSourceDoesNotStopOthers(db):
    def handler(request):
        if request.url.host == "broken.example":
            return httpx.Response(500)
        return httpx.Response(200, content=RSS)

    sources = [
        source("broken", "https://broken.example/feed"),
        source("good", "https://good.example/feed"),
        source("off", "https://good.example/off", enabled=False),
    ]

    results = fetch_all(sources, db, timeout=5, client=client(handler), now=NOW)

    assert [(r.source_id, r.status) for r in results] == [("broken", "error"), ("good", "ok")]
    assert results[1].added == 2
    assert db.get_source_state("broken").consecutive_failures == 1
    assert db.get_source_state("off") == SourceState("off")
    assert {item.source_id for item in db.items_since(NOW - timedelta(days=1))} == {"good"}


def testRefetchAddsNothingNew(db):
    http = client(serve(RSS))

    fetch_all([source()], db, timeout=5, client=http, now=NOW)
    [again] = fetch_all([source()], db, timeout=5, client=http, now=NOW)

    assert again.added == 0


@pytest.mark.parametrize(("failures", "expected"), [(0, None), (1, 60), (2, 300), (3, 900), (9, 900)])
def testRetryDelayGrowsThenHolds(failures, expected):
    assert next_retry_delay(failures, (60, 300, 900)) == expected

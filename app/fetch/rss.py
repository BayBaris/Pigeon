"""RSS ve Atom beslemelerini koşullu istekle çeker; her kaynak diğerlerinden bağımsız başarır ya da düşer."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import feedparser
import httpx

from app.config import Source
from app.models import FetchedEntry
from app.pipeline.normalize import canonicalize_url, clean_text
from app.store.db import Database, FetchStatus, SourceState

log = logging.getLogger(__name__)

USER_AGENT = "Pigeon/0.1 (RSS okuyucu)"
MAX_FEED_BYTES = 10 * 1024 * 1024
MAX_TITLE_LENGTH = 300
MAX_EXCERPT_LENGTH = 1000
MAX_PARALLEL_FETCHES = 6


@dataclass(frozen=True)
class FetchResult:
    source_id: str
    status: FetchStatus
    state: SourceState
    entries: list[FetchedEntry] = field(default_factory=list)
    skipped: int = 0
    added: int = 0
    http_status: int | None = None
    final_url: str | None = None
    error: str | None = None


def fetch_all(
    sources: Iterable[Source],
    db: Database,
    *,
    timeout: float,
    client: httpx.Client | None = None,
    now: datetime | None = None,
) -> list[FetchResult]:
    """Etkin kaynakları paralel çeker; yeni haberleri ve kaynak durumunu çağıranın thread'inde kaydeder.

    Ağ istekleri thread havuzunda, veritabanı yazımları sırayla yapılır (SQLite bağlantısı paylaşılmaz).
    """
    own_client = client is None
    if client is None:
        client = make_client(timeout)
    try:
        enabled = [source for source in sources if source.enabled]
        states = {source.id: db.get_source_state(source.id) for source in enabled}
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_FETCHES) as pool:
            fetched = list(pool.map(lambda s: fetch_source(client, s, states[s.id], now=now), enabled))

        results = []
        for result in fetched:
            if result.entries:
                result = replace(result, added=db.add_entries(result.entries))
            db.save_source_state(result.state)
            results.append(result)
        return results
    finally:
        if own_client:
            client.close()


def make_client(timeout: float) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    )


def fetch_source(
    client: httpx.Client,
    source: Source,
    state: SourceState,
    *,
    now: datetime | None = None,
) -> FetchResult:
    """Tek kaynağı çeker; hiçbir hata dışarı sızmaz, sonuçta error durumu olarak döner."""
    now = now or datetime.now(UTC)
    try:
        return _fetch(client, source, state, now)
    except httpx.TimeoutException:
        return _failed(source, state, now, "zaman aşımı")
    except httpx.TransportError as exc:
        return _failed(source, state, now, f"bağlantı kurulamadı ({type(exc).__name__})")
    except _FeedError as exc:
        return _failed(source, state, now, str(exc), exc.http_status, exc.final_url)
    except Exception as exc:
        log.exception("Beklenmeyen hata: %s", source.id)
        return _failed(source, state, now, f"beklenmeyen hata ({type(exc).__name__})")


def next_retry_delay(consecutive_failures: int, delays: Sequence[int]) -> int | None:
    """Art arda hata sayısına göre bekleme süresi; son değerde sabitlenir, hata yoksa None."""
    if consecutive_failures < 1 or not delays:
        return None
    return delays[min(consecutive_failures, len(delays)) - 1]


class _FeedError(Exception):
    def __init__(self, message: str, http_status: int | None = None, final_url: str | None = None):
        super().__init__(message)
        self.http_status = http_status
        self.final_url = final_url


def _fetch(client: httpx.Client, source: Source, state: SourceState, now: datetime) -> FetchResult:
    headers = {}
    if state.etag:
        headers["If-None-Match"] = state.etag
    if state.last_modified:
        headers["If-Modified-Since"] = state.last_modified

    with client.stream("GET", source.url, headers=headers) as response:
        final_url = str(response.url)
        if response.status_code == 304:
            return FetchResult(
                source_id=source.id,
                status="not_modified",
                state=replace(
                    state,
                    last_fetched_at=now,
                    last_status="not_modified",
                    last_error=None,
                    consecutive_failures=0,
                ),
                http_status=304,
                final_url=final_url,
            )
        if response.status_code != 200:
            raise _FeedError(f"HTTP {response.status_code}", response.status_code, final_url)
        body = _read_limited(response)
        content_type = response.headers.get("content-type", "")
        etag = response.headers.get("etag")
        last_modified = response.headers.get("last-modified")

    feed = feedparser.parse(
        body,
        response_headers={"content-type": content_type, "content-location": final_url},
    )
    if not feed.entries:
        message = "geçerli bir besleme değil" if feed.bozo else "beslemede haber yok"
        raise _FeedError(message, 200, final_url)

    entries: list[FetchedEntry] = []
    skipped = 0
    for raw in feed.entries:
        entry = _to_entry(raw, source.id, now)
        if entry is None:
            skipped += 1
        else:
            entries.append(entry)

    return FetchResult(
        source_id=source.id,
        status="ok",
        state=SourceState(
            source_id=source.id,
            etag=etag,
            last_modified=last_modified,
            last_fetched_at=now,
            last_status="ok",
        ),
        entries=entries,
        skipped=skipped,
        http_status=200,
        final_url=final_url,
    )


def _read_limited(response: httpx.Response) -> bytes:
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_FEED_BYTES:
        raise _FeedError("yanıt çok büyük", response.status_code, str(response.url))
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > MAX_FEED_BYTES:
            raise _FeedError("yanıt çok büyük", response.status_code, str(response.url))
        chunks.append(chunk)
    return b"".join(chunks)


def _to_entry(raw: Any, source_id: str, now: datetime) -> FetchedEntry | None:
    url = canonicalize_url(raw.get("link") or "")
    title = clean_text(raw.get("title"), MAX_TITLE_LENGTH)
    if url is None or not title:
        return None

    summary = raw.get("summary")
    if not summary and raw.get("content"):
        summary = raw["content"][0].get("value")
    excerpt = clean_text(summary, MAX_EXCERPT_LENGTH) or None

    return FetchedEntry(
        source_id=source_id,
        canonical_url=url,
        title=title,
        excerpt=excerpt,
        published_at=_published_at(raw, now),
        fetched_at=now,
    )


def _published_at(raw: Any, now: datetime) -> datetime | None:
    parsed = raw.get("published_parsed") or raw.get("updated_parsed")
    if not parsed:
        return None
    published = datetime(*parsed[:6], tzinfo=UTC)
    # Bazı beslemeler ileri tarihli yayın zamanı veriyor; gelecekteki haber tazelikte hep üstte kalmasın.
    return min(published, now)


def _failed(
    source: Source,
    state: SourceState,
    now: datetime,
    message: str,
    http_status: int | None = None,
    final_url: str | None = None,
) -> FetchResult:
    return FetchResult(
        source_id=source.id,
        status="error",
        state=replace(
            state,
            last_fetched_at=now,
            last_status="error",
            last_error=message,
            consecutive_failures=state.consecutive_failures + 1,
        ),
        http_status=http_status,
        final_url=final_url,
        error=message,
    )

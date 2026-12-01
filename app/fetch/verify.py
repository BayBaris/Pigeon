"""Kaynakları veritabanına yazmadan çeker ve her biri için doğrulama raporu çıkarır."""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx

from app.config import Source
from app.fetch.rss import FetchResult, fetch_source, make_client
from app.store.db import SourceState

Conditional = Literal["supported", "ignored", "no_validators", "unknown"]


@dataclass(frozen=True)
class SourceReport:
    source: Source
    result: FetchResult
    fresh: int
    undated: int
    newest: datetime | None
    conditional: Conditional
    seconds: float

    @property
    def redirected(self) -> bool:
        return self.result.final_url is not None and self.result.final_url != self.source.url


def verify_sources(
    sources: Iterable[Source],
    *,
    max_age_hours: int,
    timeout: float,
    client: httpx.Client | None = None,
    now: datetime | None = None,
) -> list[SourceReport]:
    """Her kaynağı boş durumla çeker; doğrulayıcı başlık döndüyse ikinci istekle 304 desteğini sınar."""
    now = now or datetime.now(UTC)
    own_client = client is None
    if client is None:
        client = make_client(timeout)
    try:
        return [_verify(client, source, max_age_hours, now) for source in sources]
    finally:
        if own_client:
            client.close()


def _verify(client: httpx.Client, source: Source, max_age_hours: int, now: datetime) -> SourceReport:
    started = time.perf_counter()
    result = fetch_source(client, source, SourceState(source.id), now=now)
    seconds = time.perf_counter() - started

    conditional: Conditional = "unknown"
    if result.status == "ok":
        if result.state.etag or result.state.last_modified:
            again = fetch_source(client, source, result.state, now=now)
            conditional = "supported" if again.status == "not_modified" else "ignored"
        else:
            conditional = "no_validators"

    cutoff = now - timedelta(hours=max_age_hours)
    dated = [e.published_at for e in result.entries if e.published_at is not None]
    return SourceReport(
        source=source,
        result=result,
        fresh=sum(1 for moment in dated if moment >= cutoff),
        undated=len(result.entries) - len(dated),
        newest=max(dated, default=None),
        conditional=conditional,
        seconds=seconds,
    )

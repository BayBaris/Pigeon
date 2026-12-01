"""Günün listesini kurar: çek, kümele, sınıflandır, sırala."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx

from app.classify.base import Classification, Classifier, classify_with_fallback, create_classifier
from app.config import Category, Settings, Source
from app.fetch.rss import FetchResult, fetch_all
from app.pipeline.dedupe import find_clusters
from app.pipeline.rank import RankedItem, rank
from app.store.db import Database

FALLBACK_CLASSIFIER = "rules"


@dataclass(frozen=True)
class Digest:
    sections: dict[Category, list[RankedItem]]
    candidates: int
    classifier: str
    fetch_results: list[FetchResult] = field(default_factory=list)

    @property
    def item_ids(self) -> list[int]:
        return [r.item.id for section in self.sections.values() for r in section]


def build_digest(
    db: Database,
    settings: Settings,
    sources: Sequence[Source],
    *,
    now: datetime | None = None,
    fetch: bool = True,
    client: httpx.Client | None = None,
    fresh_only: bool = False,
) -> Digest:
    """Bugün gösterilmiş haberler listede yine yer alır (aynı gün yeniden açılış aynı listeyi verir).

    fresh_only ("Yenile") bugün gösterilenleri de dışarıda bırakır.
    """
    now = now or datetime.now(UTC)
    fetch_results = []
    if fetch:
        fetch_results = fetch_all(
            sources, db, timeout=settings.fetch.timeout_seconds, client=client, now=now
        )

    cutoff = now - timedelta(hours=settings.max_age_hours)
    items = db.items_since(cutoff)
    db.set_clusters([item.id for item in items], find_clusters(items))
    items = db.items_since(cutoff)

    primary = create_classifier(settings.classifier, settings)
    fallback = (
        primary if primary.name == FALLBACK_CLASSIFIER else create_classifier(FALLBACK_CLASSIFIER, settings)
    )
    _classify_pending(db, primary, fallback, cutoff, now)

    ids = [item.id for item in items]
    results: dict[int, Classification] = db.classifications_for(ids, fallback.name, fallback.version)
    if primary is not fallback:
        results.update(db.classifications_for(ids, primary.name, primary.version))

    sections = rank(
        items,
        results,
        {source.id: source.weight for source in sources},
        now=now,
        per_category=settings.items_per_category,
        half_life_hours=settings.freshness_half_life_hours,
        max_per_source=settings.max_per_source,
        shown_ids=db.shown_item_ids(
            now - timedelta(hours=2 * settings.max_age_hours),
            until=None if fresh_only else _start_of_local_day(now),
        ),
    )
    return Digest(sections, len(items), f"{primary.name} {primary.version}", fetch_results)


def _start_of_local_day(now: datetime) -> datetime:
    return now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)


def _classify_pending(
    db: Database, primary: Classifier, fallback: Classifier, cutoff: datetime, now: datetime
) -> None:
    pending = db.unclassified_items(cutoff, primary.name, primary.version)
    if pending:
        used, results = classify_with_fallback(primary, fallback, pending)
        db.save_classifications(used.name, used.version, zip((i.id for i in pending), results), now)
    # Kurallar her zaman çalışır: fallback hazır bekler ve A ile B aynı haberlerde karşılaştırılabilir.
    if primary is not fallback:
        missing = db.unclassified_items(cutoff, fallback.name, fallback.version)
        if missing:
            db.save_classifications(
                fallback.name, fallback.version, zip((i.id for i in missing), fallback.classify(missing)), now
            )

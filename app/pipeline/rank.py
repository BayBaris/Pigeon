"""Sınıflandırılmış haberleri alan başına sıralar; her olay (küme) listede bir kez yer alır."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.classify.base import Classification
from app.config import CATEGORIES, Category
from app.models import Item


@dataclass(frozen=True)
class RankedItem:
    item: Item
    classification: Classification
    score: float
    also_in: tuple[str, ...] = ()


def rank(
    items: Sequence[Item],
    classifications: Mapping[int, Classification],
    source_weights: Mapping[str, float],
    *,
    now: datetime,
    per_category: int,
    half_life_hours: float,
    shown_ids: Collection[int] = (),
    max_per_source: int | None = None,
) -> dict[Category, list[RankedItem]]:
    """Puan = relevance x kaynak ağırlığı x tazelik; tazelik her half_life_hours'ta yarıya iner.

    Bir kümeden yalnız en yüksek puanlı haber kalır, diğer üyelerin kaynakları also_in'e yazılır.
    Daha önce gösterilmiş bir haberin kümesi (aynı olayın yeni haberleri dahil) hiç gösterilmez.
    max_per_source verilirse bir kaynak bir alanda önce en çok o kadar yer alır; başka aday kalmazsa
    boş yerler o kaynağın sıradaki haberleriyle dolar.
    """
    shown = set(shown_ids)
    groups: dict[int, list[Item]] = defaultdict(list)
    for item in items:
        groups[item.cluster_id if item.cluster_id is not None else item.id].append(item)

    best: list[RankedItem] = []
    for members in groups.values():
        if any(member.id in shown for member in members):
            continue
        scored = [
            RankedItem(member, result, _score(member, result, source_weights, now, half_life_hours))
            for member in members
            if (result := classifications.get(member.id)) is not None and result.category != "irrelevant"
        ]
        if not scored:
            continue
        top = max(scored, key=lambda r: (r.score, -r.item.id))
        others = sorted({r.item.source_id for r in scored} - {top.item.source_id})
        best.append(RankedItem(top.item, top.classification, top.score, tuple(others)))

    by_category: dict[Category, list[RankedItem]] = {category: [] for category in CATEGORIES}
    per_source: Counter[tuple[str, str]] = Counter()
    ordered = sorted(best, key=lambda r: (-r.score, r.item.id))
    capped: list[RankedItem] = []
    for ranked in ordered:
        category = ranked.classification.category
        key = (category, ranked.item.source_id)
        bucket = by_category[category]
        if len(bucket) >= per_category:
            continue
        if max_per_source is not None and per_source[key] >= max_per_source:
            capped.append(ranked)
            continue
        bucket.append(ranked)
        per_source[key] += 1

    # Kaynak sınırı çeşitlilik içindir, boş yer bırakmak için değil: başka kaynak yetmezse kalan
    # yerler sınırı aşan adaylarla doldurulur.
    for ranked in capped:
        bucket = by_category[ranked.classification.category]
        if len(bucket) < per_category:
            bucket.append(ranked)
    for bucket in by_category.values():
        bucket.sort(key=lambda r: (-r.score, r.item.id))
    return by_category


def _score(
    item: Item,
    result: Classification,
    source_weights: Mapping[str, float],
    now: datetime,
    half_life_hours: float,
) -> float:
    moment = item.published_at or item.fetched_at
    age_hours = max((now - moment).total_seconds() / 3600, 0.0)
    freshness = 0.5 ** (age_hours / half_life_hours)
    return result.relevance * source_weights.get(item.source_id, 1.0) * freshness

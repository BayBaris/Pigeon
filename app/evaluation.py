"""Gösterim ve geri bildirim kayıtlarından isabet raporu: hangi alan, kaynak ve konu gerçekten okunuyor."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from app.classify.base import Classification
from app.models import Item
from app.store.db import Database

RELEVANCE_BUCKETS = ((0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 1.01))
MIN_SHOWN_FOR_SOURCE = 5
MIN_SHOWN_FOR_TOPIC = 3
HIDDEN_RATE_WARNING = 0.5
LOW_RELEVANCE = 0.25
LIST_LIMIT = 10
CATEGORY_TITLES = {"game": "Oyun", "engineering": "Mühendislik", "ai": "Yapay zekâ", "irrelevant": "Elenen"}


@dataclass
class Counts:
    shown: int = 0
    opened: int = 0
    saved: int = 0
    hidden: int = 0

    def add(self, outcome: Outcome) -> None:
        self.shown += 1
        self.opened += outcome.opened
        self.saved += outcome.saved
        self.hidden += outcome.hidden

    def rate(self, value: int) -> float:
        return value / self.shown if self.shown else 0.0


@dataclass(frozen=True)
class Outcome:
    opened: bool
    saved: bool
    hidden: bool


@dataclass
class Report:
    since: datetime
    runs: int
    total: Counts = field(default_factory=Counts)
    by_category: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    by_source: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    by_topic: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    by_relevance: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    hidden_items: list[tuple[Item, Classification | None]] = field(default_factory=list)
    low_relevance_opened: list[tuple[Item, Classification]] = field(default_factory=list)

    @property
    def silent_sources(self) -> list[str]:
        """Yeterince gösterildiği halde hiç açılmamış ya da kaydedilmemiş kaynaklar."""
        return sorted(
            source
            for source, counts in self.by_source.items()
            if counts.shown >= MIN_SHOWN_FOR_SOURCE and counts.opened == counts.saved == 0
        )

    @property
    def disliked_topics(self) -> list[str]:
        return sorted(
            topic
            for topic, counts in self.by_topic.items()
            if counts.shown >= MIN_SHOWN_FOR_TOPIC and counts.rate(counts.hidden) >= HIDDEN_RATE_WARNING
        )


def build_report(db: Database, since: datetime) -> Report:
    """since'ten bu yana en az bir kez gösterilmiş her haberi bir kez sayar."""
    runs = db.runs_since(since)
    shown_ids = list(dict.fromkeys(item_id for _, _, ids in runs for item_id in ids))
    outcomes = _outcomes(shown_ids, db.feedback_since(since))
    items = db.items_by_ids(shown_ids)
    classes = db.latest_classifications(shown_ids)

    report = Report(since=since, runs=len(runs))
    for item_id in shown_ids:
        item = items.get(item_id)
        if item is None:
            continue
        outcome = outcomes[item_id]
        result = classes.get(item_id)
        report.total.add(outcome)
        report.by_source[item.source_id].add(outcome)
        if result is not None:
            report.by_category[result.category].add(outcome)
            report.by_relevance[_bucket(result.relevance)].add(outcome)
            for topic in result.topics or ("(yalnız kaynak)",):
                report.by_topic[f"{result.category}.{topic}"].add(outcome)
        if outcome.hidden:
            report.hidden_items.append((item, result))
        if (outcome.opened or outcome.saved) and result is not None and result.relevance < LOW_RELEVANCE:
            report.low_relevance_opened.append((item, result))
    return report


def render(report: Report) -> str:
    total = report.total
    lines = [
        f"İsabet raporu: {report.since.astimezone():%d.%m.%Y %H:%M} sonrası, {report.runs} gösterim, "
        f"{total.shown} farklı haber",
    ]
    if not total.shown:
        lines.append("\nBu dönemde gösterilmiş haber yok.")
        return "\n".join(lines)

    lines.append(
        f"Açılan %{_pct(total, total.opened)} · kaydedilen %{_pct(total, total.saved)} · "
        f"ilgilenilmeyen (⊘) %{_pct(total, total.hidden)}"
    )
    lines += _section("Alan", {CATEGORY_TITLES.get(k, k): v for k, v in report.by_category.items()})
    lines += _section("Alaka puanı", dict(sorted(report.by_relevance.items())), by_size=False)
    lines += _section("Kaynak", report.by_source)
    lines += _section("Konu", report.by_topic)

    warnings = []
    if report.silent_sources:
        warnings.append(f"Hiç açılmayan kaynaklar: {', '.join(report.silent_sources)}")
    if report.disliked_topics:
        warnings.append(f"Sık ⊘ alan konular: {', '.join(report.disliked_topics)}")
    if warnings:
        lines.append("\nUyarılar")
        lines += [f"  {warning}" for warning in warnings]

    lines += _item_list("İlgilenilmeyen haberler (son 10)", report.hidden_items)
    lines += _item_list(
        "Düşük puanlı ama açılan haberler (eksik terim adayları)", report.low_relevance_opened
    )
    return "\n".join(lines)


def _outcomes(shown_ids: Iterable[int], feedback: Iterable[tuple[int, str, datetime]]) -> dict[int, Outcome]:
    opened: set[int] = set()
    hidden: set[int] = set()
    saved: dict[int, bool] = {}
    for item_id, action, _ in feedback:
        if action == "opened":
            opened.add(item_id)
        elif action == "not_interested":
            hidden.add(item_id)
        elif action in ("saved", "unsaved"):
            saved[item_id] = action == "saved"
    return {
        item_id: Outcome(item_id in opened, saved.get(item_id, False), item_id in hidden)
        for item_id in shown_ids
    }


def _bucket(relevance: float) -> str:
    for low, high in RELEVANCE_BUCKETS:
        if low <= relevance < high:
            return f"{low:.1f}–{min(high, 1.0):.1f}"
    return "?"


def _pct(counts: Counts, value: int) -> int:
    return round(100 * counts.rate(value))


def _section(title: str, groups: Mapping[str, Counts], by_size: bool = True) -> list[str]:
    rows = sorted(groups.items(), key=lambda kv: (-kv[1].shown, kv[0])) if by_size else list(groups.items())
    width = max((len(name) for name, _ in rows), default=0)
    lines = [f"\n{title}", f"  {'':<{width}}  gösterilen  açılan  kaydedilen  ⊘"]
    for name, c in rows:
        lines.append(
            f"  {name:<{width}}  {c.shown:>10}  {_pct(c, c.opened):>5}%  {_pct(c, c.saved):>9}%  {_pct(c, c.hidden):>2}%"
        )
    return lines


def _item_list(title: str, entries: list[tuple[Item, Classification | None]]) -> list[str]:
    if not entries:
        return []
    lines = [f"\n{title}"]
    for item, result in entries[-LIST_LIMIT:]:
        detail = f"{result.category} {result.relevance:.2f}" if result else "sınıflandırma yok"
        lines.append(f"  [{item.source_id}] {item.title[:90]} ({detail})")
    return lines

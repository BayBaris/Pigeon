"""Kural tabanlı sınıflandırıcı: interests.yaml terimlerini başlık ve özette kelime sınırıyla arar."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.classify.base import Classification
from app.config import CATEGORIES, CONFIG_DIR, Category, ConfigError, Settings, load_sources
from app.models import Item

ENGINE_VERSION = "4"
CASE_SENSITIVE_MAX_LENGTH = 3


@dataclass(frozen=True)
class Term:
    """Tek terim. Sonu * ile biten terim Türkçe kökdür: eklerle eşleşir ve Türkçe harf kurallarıyla küçültülür."""

    text: str
    pattern: re.Pattern[str]
    turkish: bool = False

    @classmethod
    def compile(cls, text: str) -> Term:
        if text.endswith("*"):
            stem = turkish_lower(text[:-1].strip())
            return cls(text, re.compile(rf"(?<!\w){re.escape(stem)}\w*"), turkish=True)
        body = re.escape(text)
        if len(text) <= CASE_SENSITIVE_MAX_LENGTH:
            return cls(text, re.compile(rf"(?<!\w){body}(?!\w)"))
        return cls(text, re.compile(rf"(?<!\w){body}(?:'s|es|s)?(?!\w)", re.IGNORECASE))

    def found_in(self, text: str) -> bool:
        return self.pattern.search(turkish_lower(text) if self.turkish else text) is not None


def turkish_lower(text: str) -> str:
    """str.lower() I'yı i yapar; Türkçede I'nın küçüğü ı, İ'nin küçüğü i'dir."""
    return text.replace("I", "ı").replace("İ", "i").lower()


@dataclass(frozen=True)
class Topic:
    """needs_context: konu yalnız kaynak aynı alandaysa ya da aynı alanın başka bir konusu da eşleştiyse sayılır."""

    category: Category
    name: str
    weight: float
    terms: tuple[Term, ...]
    needs_context: bool = False


@dataclass(frozen=True)
class Exclusion:
    name: str
    terms: tuple[Term, ...]
    unless_category: Category | None
    unless_topics: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Interests:
    topics: tuple[Topic, ...]
    exclusions: tuple[Exclusion, ...]
    title_weight: float
    excerpt_weight: float
    source_hint: float
    relevance_scale: float
    digest: str


@dataclass(frozen=True)
class _Hit:
    topic: Topic
    term: str
    in_title: bool


class RulesClassifier:
    name = "rules"

    def __init__(self, interests: Interests, source_categories: Mapping[str, Category]) -> None:
        self.interests = interests
        self.source_categories = dict(source_categories)
        self.version = f"{ENGINE_VERSION}+{interests.digest}"

    def classify(self, items: Sequence[Item]) -> list[Classification]:
        return [self._classify_one(item) for item in items]

    def _classify_one(self, item: Item) -> Classification:
        title = item.title
        excerpt = item.excerpt or ""
        hint = self.source_categories.get(item.source_id)
        hits = [hit for topic in self.interests.topics if (hit := _first_hit(topic, title, excerpt))]
        hits = [hit for hit in hits if _has_context(hit, hits, hint)]

        term_scores = {category: 0.0 for category in CATEGORIES}
        for hit in hits:
            factor = self.interests.title_weight if hit.in_title else self.interests.excerpt_weight
            term_scores[hit.topic.category] += hit.topic.weight * factor

        for exclusion in self.interests.exclusions:
            matched = next((t.text for t in exclusion.terms if t.found_in(title) or t.found_in(excerpt)), None)
            if matched is None:
                continue
            if exclusion.unless_category and term_scores[exclusion.unless_category] > 0:
                continue
            if any(_keeps(hit.topic, exclusion.unless_topics) for hit in hits):
                continue
            return Classification("irrelevant", (), 0.0, (f"dışlandı ({exclusion.name}): {matched}",))

        scores = dict(term_scores)
        if hint is not None:
            scores[hint] += self.interests.source_hint

        best = max(scores.values())
        if best <= 0:
            return Classification("irrelevant", (), 0.0, ("eşleşme yok",))
        leaders = [c for c in CATEGORIES if scores[c] == best]
        category = hint if hint in leaders else leaders[0]

        chosen = [hit for hit in hits if hit.topic.category == category]
        reasons = [f"{'başlık' if hit.in_title else 'özet'}: {hit.term} ({hit.topic.name})" for hit in chosen]
        if hint == category:
            reasons.append(f"kaynak: {item.source_id}")
        return Classification(
            category=category,
            topics=tuple(hit.topic.name for hit in chosen),
            relevance=round(best / (best + self.interests.relevance_scale), 4),
            reasons=tuple(reasons),
        )


def create(settings: Settings) -> RulesClassifier:
    sources = load_sources()
    return RulesClassifier(load_interests(), {s.id: s.category for s in sources})


def load_interests(path: Path = CONFIG_DIR / "interests.yaml") -> Interests:
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except FileNotFoundError as exc:
        raise ConfigError(f"{path.name} bulunamadı") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name} okunamadı: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name}: en üst düzey bir eşleme olmalı")

    scoring = _mapping(data.get("scoring"), "scoring")
    categories = _mapping(data.get("categories"), "categories")

    topics: list[Topic] = []
    for category, topic_map in categories.items():
        if category not in CATEGORIES:
            raise ConfigError(f"interests: bilinmeyen alan '{category}'")
        for name, spec in _mapping(topic_map, category).items():
            spec = _mapping(spec, f"{category}.{name}")
            topics.append(
                Topic(category, name, _positive(spec.get("weight"), f"{category}.{name}.weight"),
                      _terms(spec.get("terms"), f"{category}.{name}"),
                      _flag(spec.get("needs_context", False), f"{category}.{name}.needs_context"))
            )

    exclusions: list[Exclusion] = []
    for name, spec in (_mapping(data["exclude"], "exclude") if "exclude" in data else {}).items():
        spec = _mapping(spec, f"exclude.{name}")
        unless = spec.get("unless_category")
        if unless is not None and unless not in CATEGORIES:
            raise ConfigError(f"interests: exclude.{name}.unless_category bilinmeyen alan")
        unless_topics = spec.get("unless_topics", [])
        known = {f"{topic.category}.{topic.name}" for topic in topics} | set(CATEGORIES)
        if not isinstance(unless_topics, list) or not set(unless_topics) <= known:
            raise ConfigError(f"interests: exclude.{name}.unless_topics bilinmeyen konu içeriyor")
        exclusions.append(
            Exclusion(name, _terms(spec.get("terms"), f"exclude.{name}"), unless, frozenset(unless_topics))
        )

    return Interests(
        topics=tuple(topics),
        exclusions=tuple(exclusions),
        title_weight=_positive(scoring.get("title_weight"), "scoring.title_weight"),
        excerpt_weight=_positive(scoring.get("excerpt_weight"), "scoring.excerpt_weight"),
        source_hint=_non_negative(scoring.get("source_hint"), "scoring.source_hint"),
        relevance_scale=_positive(scoring.get("relevance_scale"), "scoring.relevance_scale"),
        digest=hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:8],
    )


def _keeps(topic: Topic, unless_topics: frozenset[str]) -> bool:
    return topic.category in unless_topics or f"{topic.category}.{topic.name}" in unless_topics


def _first_hit(topic: Topic, title: str, excerpt: str) -> _Hit | None:
    """Konu başına tek isabet sayılır; başlıktaki isabet özettekinden önce gelir."""
    for term in topic.terms:
        if term.found_in(title):
            return _Hit(topic, term.text, True)
    for term in topic.terms:
        if term.found_in(excerpt):
            return _Hit(topic, term.text, False)
    return None


def _has_context(hit: _Hit, hits: list[_Hit], hint: Category | None) -> bool:
    if not hit.topic.needs_context or hint == hit.topic.category:
        return True
    return any(other.topic.category == hit.topic.category and not other.topic.needs_context for other in hits)


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"interests: {where} true ya da false olmalı")
    return value


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise ConfigError(f"interests: '{where}' boş olmayan bir eşleme olmalı")
    return value


def _terms(value: Any, where: str) -> tuple[Term, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError(f"interests: {where}.terms boş olmayan bir liste olmalı")
    texts = [str(v).strip() for v in value]
    if not all(texts):
        raise ConfigError(f"interests: {where}.terms içinde boş terim var")
    return tuple(Term.compile(text) for text in texts)


def _positive(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ConfigError(f"interests: {where} pozitif bir sayı olmalı")
    return float(value)


def _non_negative(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ConfigError(f"interests: {where} sıfır ya da pozitif bir sayı olmalı")
    return float(value)

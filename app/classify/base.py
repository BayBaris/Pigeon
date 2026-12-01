"""Sınıflandırıcı sözleşmesi; pipeline ve arayüz yalnız bunu bilir."""

from __future__ import annotations

import importlib
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, get_args

from app.config import Settings
from app.models import Item

log = logging.getLogger(__name__)

Verdict = Literal["game", "engineering", "ai", "irrelevant"]
VERDICTS: tuple[Verdict, ...] = get_args(Verdict)

_CLASSIFIER_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class ClassifierError(RuntimeError):
    """Sınıflandırıcı bulunamadı, kurulamadı ya da geçersiz sonuç döndürdü."""


@dataclass(frozen=True)
class Classification:
    category: Verdict
    topics: tuple[str, ...]
    relevance: float
    reasons: tuple[str, ...]
    summary: str | None = None

    def __post_init__(self) -> None:
        if self.category not in VERDICTS:
            raise ValueError(f"Geçersiz kategori: {self.category!r}")
        if not 0.0 <= self.relevance <= 1.0:
            raise ValueError(f"relevance 0 ile 1 arasında olmalı: {self.relevance}")


class Classifier(Protocol):
    name: str
    version: str

    def classify(self, items: Sequence[Item]) -> list[Classification]:
        """Her haber için, aynı sırayla bir sınıflandırma döndürür."""
        ...


def create_classifier(name: str, settings: Settings) -> Classifier:
    """app.classify.<name> modülündeki create(settings) fonksiyonuyla sınıflandırıcıyı kurar.

    Yeni bir sınıflandırıcı için o adda bir modül eklemek ve ayarda adını yazmak yeterlidir.
    """
    if not _CLASSIFIER_NAME.match(name) or name == "base":
        raise ClassifierError(f"Geçersiz sınıflandırıcı adı: {name!r}")
    try:
        module = importlib.import_module(f"app.classify.{name}")
    except ModuleNotFoundError as exc:
        if exc.name != f"app.classify.{name}":
            raise
        raise ClassifierError(f"'{name}' adında bir sınıflandırıcı yok") from exc

    factory = getattr(module, "create", None)
    if not callable(factory):
        raise ClassifierError(f"app.classify.{name} modülünde create(settings) yok")
    return factory(settings)


def classify_with_fallback(
    primary: Classifier, fallback: Classifier, items: Sequence[Item]
) -> tuple[Classifier, list[Classification]]:
    """Önce primary'yi dener; hata ya da eksik sonuçta fallback'e geçer ve hangisinin kullanıldığını döndürür."""
    if primary is fallback:
        return primary, _checked(primary, items)
    try:
        return primary, _checked(primary, items)
    except Exception:
        log.exception("%s başarısız oldu, %s kullanılıyor", primary.name, fallback.name)
        return fallback, _checked(fallback, items)


def _checked(classifier: Classifier, items: Sequence[Item]) -> list[Classification]:
    results = classifier.classify(items)
    if len(results) != len(items):
        raise ClassifierError(
            f"{classifier.name} {len(items)} haber için {len(results)} sonuç döndürdü"
        )
    return results

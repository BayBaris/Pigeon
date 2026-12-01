"""Katmanlar arasında taşınan haber kayıtları."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class FetchedEntry:
    """Beslemeden yeni çekilmiş, henüz veritabanında kimliği olmayan haber."""

    source_id: str
    canonical_url: str
    title: str
    excerpt: str | None
    published_at: datetime | None
    fetched_at: datetime


@dataclass(frozen=True)
class Item:
    """Veritabanında saklanan haber."""

    id: int
    source_id: str
    canonical_url: str
    title: str
    excerpt: str | None
    published_at: datetime | None
    fetched_at: datetime
    cluster_id: int | None = None

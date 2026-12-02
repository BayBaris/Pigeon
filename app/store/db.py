"""SQLite deposu: şemayı günceller, haberleri ve kaynak durumunu okur ve yazar."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from app.classify.base import Classification
from app.models import FetchedEntry, Item

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
DB_FILE_NAME = "pigeon.db"

FetchStatus = Literal["ok", "not_modified", "error"]
FeedbackAction = Literal["opened", "saved", "unsaved", "dismissed", "not_interested"]

_MIGRATION_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    """Migration dosyaları eksik, sırasız ya da uygulanamadı."""


@dataclass(frozen=True)
class SourceState:
    """Bir kaynağın son çekiminden kalan koşullu istek bilgisi ve hata sayacı."""

    source_id: str
    etag: str | None = None
    last_modified: str | None = None
    last_fetched_at: datetime | None = None
    last_status: FetchStatus | None = None
    last_error: str | None = None
    consecutive_failures: int = 0


def default_data_dir() -> Path:
    """PIGEON_DATA_DIR verilmişse onu, yoksa %LOCALAPPDATA%\\Pigeon klasörünü döndürür."""
    override = os.environ.get("PIGEON_DATA_DIR")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "Pigeon"


class Database:
    def __init__(self, path: Path | None = None, migrations_dir: Path = MIGRATIONS_DIR) -> None:
        if path is None:
            path = default_data_dir() / DB_FILE_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        try:
            migrate(self._conn, migrations_dir)
        except Exception:
            self._conn.close()
            raise

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def schema_version(self) -> int:
        return self._conn.execute("PRAGMA user_version").fetchone()[0]

    def add_entries(self, entries: Iterable[FetchedEntry]) -> int:
        """Daha önce görülmemiş adresleri ekler; eklenen satır sayısını döndürür."""
        rows = [
            (
                e.source_id,
                e.canonical_url,
                e.title,
                e.excerpt,
                _to_text(e.published_at) if e.published_at else None,
                _to_text(e.fetched_at),
            )
            for e in entries
        ]
        with self._conn:
            before = self._conn.total_changes
            self._conn.executemany(
                "INSERT OR IGNORE INTO items"
                " (source_id, canonical_url, title, excerpt, published_at, fetched_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            return self._conn.total_changes - before

    def items_since(self, cutoff: datetime) -> list[Item]:
        """Yayın zamanı (yoksa çekilme zamanı) cutoff'tan yeni haberleri, yeniden eskiye döndürür."""
        rows = self._conn.execute(
            "SELECT * FROM items WHERE COALESCE(published_at, fetched_at) >= ?"
            " ORDER BY COALESCE(published_at, fetched_at) DESC, id DESC",
            (_to_text(cutoff),),
        ).fetchall()
        return [_row_to_item(row) for row in rows]

    def set_clusters(self, item_ids: Iterable[int], clusters: Mapping[int, int]) -> None:
        """item_ids içindeki her haberin cluster_id'sini clusters'tan yazar; kümede olmayanı boşaltır."""
        with self._conn:
            self._conn.executemany(
                "UPDATE items SET cluster_id = ? WHERE id = ?",
                [(clusters.get(item_id), item_id) for item_id in item_ids],
            )

    def unclassified_items(self, cutoff: datetime, classifier_name: str, classifier_version: str) -> list[Item]:
        """cutoff'tan yeni olup bu sınıflandırıcı sürümünün henüz görmediği haberler."""
        rows = self._conn.execute(
            "SELECT * FROM items WHERE COALESCE(published_at, fetched_at) >= ?"
            " AND NOT EXISTS (SELECT 1 FROM classifications c WHERE c.item_id = items.id"
            "  AND c.classifier_name = ? AND c.classifier_version = ?)"
            " ORDER BY id",
            (_to_text(cutoff), classifier_name, classifier_version),
        ).fetchall()
        return [_row_to_item(row) for row in rows]

    def save_classifications(
        self,
        classifier_name: str,
        classifier_version: str,
        results: Iterable[tuple[int, Classification]],
        created_at: datetime,
    ) -> int:
        """Sonuçları ekler; aynı haber ve sürüm için var olan satıra dokunmaz. Eklenen sayıyı döndürür."""
        rows = [
            (
                item_id,
                classifier_name,
                classifier_version,
                c.category,
                json.dumps(list(c.topics), ensure_ascii=False),
                c.relevance,
                json.dumps(list(c.reasons), ensure_ascii=False),
                c.summary,
                _to_text(created_at),
            )
            for item_id, c in results
        ]
        with self._conn:
            before = self._conn.total_changes
            self._conn.executemany(
                "INSERT OR IGNORE INTO classifications"
                " (item_id, classifier_name, classifier_version, category, topics, relevance,"
                "  reasons, summary, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            return self._conn.total_changes - before

    def classifications_for(
        self, item_ids: Iterable[int], classifier_name: str, classifier_version: str
    ) -> dict[int, Classification]:
        ids = list(item_ids)
        if not ids:
            return {}
        placeholders = ", ".join("?" * len(ids))
        rows = self._conn.execute(
            f"SELECT * FROM classifications WHERE item_id IN ({placeholders})"
            " AND classifier_name = ? AND classifier_version = ?",
            (*ids, classifier_name, classifier_version),
        ).fetchall()
        return {
            row["item_id"]: Classification(
                category=row["category"],
                topics=tuple(json.loads(row["topics"])),
                relevance=row["relevance"],
                reasons=tuple(json.loads(row["reasons"])),
                summary=row["summary"],
            )
            for row in rows
        }

    def record_run(self, trigger: Literal["auto", "manual"], shown_at: datetime, item_ids: Sequence[int]) -> None:
        """Gösterimi kaydeder; date alanı gösterimin yerel tarihidir."""
        with self._conn:
            self._conn.execute(
                "INSERT INTO runs (date, trigger, shown_at, item_ids) VALUES (?, ?, ?, ?)",
                (shown_at.astimezone().date().isoformat(), trigger, _to_text(shown_at), json.dumps(list(item_ids))),
            )

    def forget_today(self, now: datetime) -> int:
        """Bugünün otomatik gösterimlerini siler; yalnız geliştirme ve elle deneme içindir."""
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM runs WHERE trigger = 'auto' AND date = ?", (now.astimezone().date().isoformat(),)
            )
            return cursor.rowcount

    def last_auto_run_date(self) -> date | None:
        row = self._conn.execute("SELECT MAX(date) FROM runs WHERE trigger = 'auto'").fetchone()
        return date.fromisoformat(row[0]) if row[0] else None

    def shown_item_ids(self, since: datetime, until: datetime | None = None) -> set[int]:
        """since ile until (verilmişse, hariç) arasındaki gösterimlerde yer almış haberler."""
        query = "SELECT item_ids FROM runs WHERE shown_at >= ?"
        params = [_to_text(since)]
        if until is not None:
            query += " AND shown_at < ?"
            params.append(_to_text(until))
        rows = self._conn.execute(query, params)
        return {item_id for (ids,) in rows for item_id in json.loads(ids)}

    def add_feedback(self, item_ids: Iterable[int], action: FeedbackAction, created_at: datetime) -> None:
        with self._conn:
            self._conn.executemany(
                "INSERT INTO feedback (item_id, action, created_at) VALUES (?, ?, ?)",
                [(item_id, action, _to_text(created_at)) for item_id in item_ids],
            )

    def feedback_ids(self, item_ids: Iterable[int], action: FeedbackAction) -> set[int]:
        ids = list(item_ids)
        if not ids:
            return set()
        placeholders = ", ".join("?" * len(ids))
        rows = self._conn.execute(
            f"SELECT DISTINCT item_id FROM feedback WHERE action = ? AND item_id IN ({placeholders})",
            (action, *ids),
        )
        return {row[0] for row in rows}

    def saved_items(self) -> list[tuple[Item, datetime, str | None]]:
        """Son kaydetme eylemi geri alınmamış haberler, en son kaydedilen önce; alan bilinmiyorsa None."""
        rows = self._conn.execute(
            """
            WITH latest AS (
                SELECT item_id, action, created_at,
                       ROW_NUMBER() OVER (PARTITION BY item_id ORDER BY created_at DESC, id DESC) AS n
                FROM feedback WHERE action IN ('saved', 'unsaved')
            )
            SELECT items.*, latest.created_at AS saved_at,
                   (SELECT category FROM classifications c WHERE c.item_id = items.id
                    ORDER BY c.created_at DESC, c.id DESC LIMIT 1) AS category
            FROM latest JOIN items ON items.id = latest.item_id
            WHERE latest.n = 1 AND latest.action = 'saved'
            ORDER BY latest.created_at DESC, items.id DESC
            """
        ).fetchall()
        return [(_row_to_item(row), _from_text(row["saved_at"]), row["category"]) for row in rows]

    def saved_ids(self, item_ids: Iterable[int]) -> set[int]:
        wanted = set(item_ids)
        return {item.id for item, _, _ in self.saved_items() if item.id in wanted}

    def runs_since(self, since: datetime) -> list[tuple[str, datetime, list[int]]]:
        """since'ten bu yana gösterimler: (trigger, shown_at, item_ids), eskiden yeniye."""
        rows = self._conn.execute(
            "SELECT trigger, shown_at, item_ids FROM runs WHERE shown_at >= ? ORDER BY shown_at, id",
            (_to_text(since),),
        )
        return [(trigger, _from_text(shown_at), json.loads(ids)) for trigger, shown_at, ids in rows]

    def feedback_since(self, since: datetime) -> list[tuple[int, FeedbackAction, datetime]]:
        rows = self._conn.execute(
            "SELECT item_id, action, created_at FROM feedback WHERE created_at >= ? ORDER BY created_at, id",
            (_to_text(since),),
        )
        return [(item_id, action, _from_text(created_at)) for item_id, action, created_at in rows]

    def items_by_ids(self, item_ids: Iterable[int]) -> dict[int, Item]:
        ids = list(item_ids)
        if not ids:
            return {}
        placeholders = ", ".join("?" * len(ids))
        rows = self._conn.execute(f"SELECT * FROM items WHERE id IN ({placeholders})", ids)
        return {row["id"]: _row_to_item(row) for row in rows}

    def latest_classifications(self, item_ids: Iterable[int]) -> dict[int, Classification]:
        """Her haberin en son yazılmış sınıflandırması, hangi sınıflandırıcıdan geldiğine bakmadan."""
        ids = list(item_ids)
        if not ids:
            return {}
        placeholders = ", ".join("?" * len(ids))
        rows = self._conn.execute(
            f"""
            SELECT * FROM (
                SELECT c.*, ROW_NUMBER() OVER (PARTITION BY item_id ORDER BY created_at DESC, id DESC) AS n
                FROM classifications c WHERE item_id IN ({placeholders})
            ) WHERE n = 1
            """,
            ids,
        )
        return {
            row["item_id"]: Classification(
                category=row["category"],
                topics=tuple(json.loads(row["topics"])),
                relevance=row["relevance"],
                reasons=tuple(json.loads(row["reasons"])),
                summary=row["summary"],
            )
            for row in rows
        }

    def get_source_state(self, source_id: str) -> SourceState:
        row = self._conn.execute(
            "SELECT * FROM source_state WHERE source_id = ?", (source_id,)
        ).fetchone()
        if row is None:
            return SourceState(source_id)
        return SourceState(
            source_id=row["source_id"],
            etag=row["etag"],
            last_modified=row["last_modified"],
            last_fetched_at=_from_text(row["last_fetched_at"]),
            last_status=row["last_status"],
            last_error=row["last_error"],
            consecutive_failures=row["consecutive_failures"],
        )

    def save_source_state(self, state: SourceState) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO source_state"
                " (source_id, etag, last_modified, last_fetched_at, last_status, last_error,"
                "  consecutive_failures)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (source_id) DO UPDATE SET"
                "  etag = excluded.etag, last_modified = excluded.last_modified,"
                "  last_fetched_at = excluded.last_fetched_at, last_status = excluded.last_status,"
                "  last_error = excluded.last_error,"
                "  consecutive_failures = excluded.consecutive_failures",
                (
                    state.source_id,
                    state.etag,
                    state.last_modified,
                    _to_text(state.last_fetched_at) if state.last_fetched_at else None,
                    state.last_status,
                    state.last_error,
                    state.consecutive_failures,
                ),
            )


def migrate(conn: sqlite3.Connection, migrations_dir: Path = MIGRATIONS_DIR) -> int:
    """Uygulanmamış migration'ları sırayla, her birini tek işlemde uygular; son sürümü döndürür."""
    migrations = _load_migrations(migrations_dir)
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > len(migrations):
        raise MigrationError(
            f"Veritabanı sürümü {current}, bu uygulama en çok {len(migrations)} biliyor"
        )

    for version, script in migrations[current:]:
        try:
            conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.rollback()
            raise MigrationError(f"{version:03d} numaralı migration uygulanamadı: {exc}") from exc
    return len(migrations)


def _load_migrations(migrations_dir: Path) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for path in sorted(migrations_dir.glob("*.sql")):
        match = _MIGRATION_NAME.match(path.name)
        if not match:
            raise MigrationError(f"Migration adı NNN_ad.sql biçiminde olmalı: {path.name}")
        found.append((int(match[1]), path.read_text(encoding="utf-8")))

    expected = list(range(1, len(found) + 1))
    if [version for version, _ in found] != expected:
        raise MigrationError("Migration numaraları 001'den başlayıp boşluksuz artmalı")
    return found


def _to_text(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("Saat dilimi olmayan zaman saklanamaz")
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _from_text(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _row_to_item(row: sqlite3.Row) -> Item:
    return Item(
        id=row["id"],
        source_id=row["source_id"],
        canonical_url=row["canonical_url"],
        title=row["title"],
        excerpt=row["excerpt"],
        published_at=_from_text(row["published_at"]),
        fetched_at=_from_text(row["fetched_at"]),
        cluster_id=row["cluster_id"],
    )

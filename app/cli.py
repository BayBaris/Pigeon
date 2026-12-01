"""Komut satırı: kaynak doğrulama raporu ve elle besleme çekme."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime

from app.config import ConfigError, load_settings, load_sources
from app.fetch.rss import FetchResult, fetch_all
from app.fetch.verify import SourceReport, verify_sources
from app.store.db import Database

CONDITIONAL_LABELS = {
    "supported": "var",
    "ignored": "yok (200)",
    "no_validators": "başlık yok",
    "unknown": "-",
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app", description="Pigeon haber bülteni")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify-sources", help="kaynakları kaydetmeden çeker ve rapor basar")
    commands.add_parser("fetch", help="etkin kaynakları çeker ve yeni haberleri kaydeder")
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
        sources = load_sources()
    except ConfigError as exc:
        print(f"Ayar hatası: {exc}", file=sys.stderr)
        return 2

    if args.command == "verify-sources":
        reports = verify_sources(
            sources, max_age_hours=settings.max_age_hours, timeout=settings.fetch.timeout_seconds
        )
        print(render_report(reports, settings.max_age_hours))
        return 0 if all(r.result.status == "ok" for r in reports if r.source.enabled) else 1

    with Database() as db:
        results = fetch_all(sources, db, timeout=settings.fetch.timeout_seconds)
        print(render_fetch(results))
        print(f"\nVeritabanı: {db.path}")
    return 0 if all(r.status != "error" for r in results) else 1


def render_report(reports: Sequence[SourceReport], max_age_hours: int) -> str:
    header = ("Kaynak", "Alan", "Durum", "HTTP", "Haber", f"Son {max_age_hours} sa", "En yeni", "Koşullu", "Süre")
    rows = [
        (
            r.source.id + ("" if r.source.enabled else " (kapalı)"),
            r.source.category,
            r.result.status,
            str(r.result.http_status or "-"),
            str(len(r.result.entries)),
            str(r.fresh),
            _local(r.newest),
            CONDITIONAL_LABELS[r.conditional],
            f"{r.seconds:.1f} sn",
        )
        for r in reports
    ]
    lines = [_table(header, rows)]

    notes = []
    for r in reports:
        if r.result.error:
            notes.append(f"{r.source.id}: {r.result.error}")
        if r.redirected:
            notes.append(f"{r.source.id}: {r.source.url} -> {r.result.final_url}")
        if r.result.skipped:
            notes.append(f"{r.source.id}: {r.result.skipped} haber geçersiz bağlantı ya da boş başlık yüzünden atlandı")
        if r.undated:
            notes.append(f"{r.source.id}: {r.undated} haberin yayın tarihi yok")
    if notes:
        lines.append("\nNotlar")
        lines.extend(f"  {note}" for note in notes)

    ok = sum(1 for r in reports if r.result.status == "ok")
    lines.append(f"\n{ok}/{len(reports)} kaynak çalışıyor.")
    return "\n".join(lines)


def render_fetch(results: Sequence[FetchResult]) -> str:
    header = ("Kaynak", "Durum", "Haber", "Yeni", "Hata")
    rows = [
        (r.source_id, r.status, str(len(r.entries)), str(r.added), r.error or "")
        for r in results
    ]
    return _table(header, rows)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [max(len(cell) for cell in column) for column in zip(header, *rows)]

    def render(cells: Sequence[str]) -> str:
        return "  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip()

    return "\n".join([render(header), render(["-" * w for w in widths]), *map(render, rows)])


def _local(moment: datetime | None) -> str:
    return moment.astimezone().strftime("%d.%m %H:%M") if moment else "-"

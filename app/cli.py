"""Komut satırı: kaynak doğrulama raporu, besleme çekme ve günün listesi."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from app import logs
from app.config import ConfigError, load_settings, load_sources
from app.fetch.rss import FetchResult, fetch_all
from app.fetch.verify import SourceReport, verify_sources
from app.pipeline.digest import Digest, build_digest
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
    run = commands.add_parser("run", help="günün listesini kurar ve basar")
    run.add_argument("--dry-run", action="store_true", help="gösterimi kaydetmez")
    run.add_argument("--no-fetch", action="store_true", help="çekmeden, kayıtlı haberlerle çalışır")
    commands.add_parser("reset-today", help="bugünün otomatik gösterimini ve susturmayı unutur (deneme için)")
    evaluate = commands.add_parser("evaluate", help="gösterim ve geri bildirimden isabet raporu basar")
    evaluate.add_argument("--days", type=int, default=7, help="kaç günlük kayıt (varsayılan 7)")
    commands.add_parser("tray", help="tepsi uygulamasını başlatır (oturum açılışında çalışan biçim)")
    preview = commands.add_parser("popup", help="günün listesini pop-up olarak önizler (kaydetmez)")
    preview.add_argument("--no-fetch", action="store_true", help="çekmeden, kayıtlı haberlerle çalışır")
    preview.add_argument("--mode", choices=["panel", "compact"], help="açılış biçimi")
    args = parser.parse_args(argv)
    logs.setup()
    logging.getLogger("pigeon").info("Komut: %s", args.command)

    if args.command == "reset-today":
        from PySide6.QtCore import QSettings

        with Database() as db:
            removed = db.forget_today(datetime.now(UTC))
        QSettings("Pigeon", "Pigeon").remove("muted_on")
        print(f"Bugünün {removed} otomatik gösterimi ve susturma kaydı silindi. Tepsi uygulamasını yeniden başlat.")
        return 0

    if args.command == "evaluate":
        from app.evaluation import build_report, render

        with Database() as db:
            print(render(build_report(db, datetime.now(UTC) - timedelta(days=args.days))))
        return 0

    if args.command == "tray":
        from app.main import main as tray_main

        return tray_main()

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

    if args.command == "popup":
        return _preview_popup(settings, sources, fetch=not args.no_fetch, mode=args.mode)

    if args.command == "run":
        now = datetime.now(UTC)
        with Database() as db:
            digest = build_digest(db, settings, sources, now=now, fetch=not args.no_fetch)
            if not args.dry_run:
                db.record_run("manual", now, digest.item_ids)
        print(render_digest(digest, now))
        return 0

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


def _preview_popup(settings, sources, *, fetch: bool, mode: str | None) -> int:
    from PySide6.QtWidgets import QApplication

    from app.ui.popup import Popup, remember_mode, rows_from_digest, stored_mode

    now = datetime.now(UTC)
    with Database() as db:
        digest = build_digest(db, settings, sources, now=now, fetch=fetch)
    app = QApplication([])
    popup = Popup(rows_from_digest(digest, now), now.astimezone(), mode or stored_mode())
    popup.mode_changed.connect(remember_mode)
    for name in ("opened", "saved", "not_interested"):
        getattr(popup, name).connect(lambda item_id, name=name: print(f"{name}: {item_id}"))
    popup.dismissed.connect(app.quit)
    popup.show_at_corner()
    return app.exec()


SECTION_TITLES = {"game": "Oyun sektörü", "engineering": "Bilgisayar mühendisliği", "ai": "Yapay zekâ"}


def render_digest(digest: Digest, now: datetime) -> str:
    lines = [f"{digest.candidates} aday haber, sınıflandırıcı {digest.classifier}"]
    failed = [r.source_id for r in digest.fetch_results if r.status == "error"]
    if failed:
        lines.append(f"Çekilemeyen kaynaklar: {', '.join(failed)}")
    for category, ranked in digest.sections.items():
        lines.append(f"\n{SECTION_TITLES[category]} ({len(ranked)})")
        for position, r in enumerate(ranked, start=1):
            moment = r.item.published_at or r.item.fetched_at
            hours = int((now - moment).total_seconds() // 3600)
            also = f" +{len(r.also_in)}" if r.also_in else ""
            lines.append(f"  {position}. {r.item.title}")
            lines.append(
                f"     {r.item.source_id}{also} · {hours} sa önce · puan {r.score:.2f}"
                f" · {', '.join(r.classification.topics) or 'yalnız kaynak'}"
            )
    return "\n".join(lines)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [max(len(cell) for cell in column) for column in zip(header, *rows)]

    def render(cells: Sequence[str]) -> str:
        return "  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip()

    return "\n".join([render(header), render(["-" * w for w in widths]), *map(render, rows)])


def _local(moment: datetime | None) -> str:
    return moment.astimezone().strftime("%d.%m %H:%M") if moment else "-"

"""Tepsi uygulaması: tek instance, dakikalık zamanlayıcı, arka planda çekme ve pop-up."""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta

from PySide6.QtCore import QObject, QSettings, Qt, QtMsgType, QTimer, QUrl, Signal, qInstallMessageHandler
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.config import CONFIG_DIR, ConfigError, Settings, load_settings, load_sources
from app.desktop import InstanceServer, is_fullscreen_busy, notify_running_instance
from app.fetch.rss import next_retry_delay
from app.pipeline.digest import Digest, build_digest
from app.scheduler import DayState, Decision, decide
from app.store.db import Database, FeedbackAction
from app.ui.popup import SECTION_TITLES, Popup, Row, remember_mode, rows_from_digest, stored_mode

log = logging.getLogger(__name__)

TICK_MS = 60_000
Trigger = str


def run_in_thread(job: Callable[[], None]) -> None:
    threading.Thread(target=job, daemon=True).start()


class Pigeon(QObject):
    """Zamanlayıcıyı, arka plan çekimini ve pop-up'ı yönetir; Qt ana thread'inde yaşar."""

    digest_ready = Signal(object, str)
    digest_failed = Signal(str, str)

    def __init__(
        self,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        fullscreen: Callable[[], bool] = is_fullscreen_busy,
        build: Callable[[datetime, bool], Digest] | None = None,
        background: Callable[[Callable[[], None]], None] = run_in_thread,
        database: Database | None = None,
        settings_store: QSettings | None = None,
        load: Callable[[], Settings] = load_settings,
    ) -> None:
        super().__init__()
        self.clock = clock
        self.load = load
        self.fullscreen = fullscreen
        self.build = build or _build_from_disk
        self.background = background
        self.db = database or Database()
        self.store = settings_store or QSettings("Pigeon", "Pigeon")
        self.state = DayState(self.db.last_auto_run_date(), muted_on=_stored_date(self.store, "muted_on"))
        self.busy = False
        self.failures = 0
        self.retry_at: datetime | None = None
        self.popup: Popup | None = None
        self.today: tuple[date, Digest] | None = None
        self.config_error: str | None = None
        self.notify: Callable[[str], None] = lambda message: None
        self.last_decision: Decision | None = None

        self.digest_ready.connect(self._on_ready)
        self.digest_failed.connect(self._on_failed)

    def tick(self) -> Decision | None:
        """Zamanlayıcı her dakika çağırır; uykudan dönüşte ilk tik kaçırılan kararı verir."""
        if self.busy:
            return None
        now = self.clock()
        if self.retry_at is not None and now < self.retry_at:
            return None
        settings = self._settings()
        if settings is None:
            return None

        decision = decide(
            now,
            self.state,
            window_start=settings.window_start,
            window_end=settings.window_end,
            after_window=settings.after_window,
            fullscreen=self.fullscreen(),
        )
        if decision is not self.last_decision:
            log.info("Zamanlayıcı kararı: %s", decision.value)
            self.last_decision = decision
        if decision is Decision.DEFER:
            self.state = replace(self.state, deferred_on=now.date())
        elif decision is Decision.SHOW:
            self.start("auto")
        return decision

    def show_now(self) -> None:
        """Açık pop-up'ı öne getirir; yoksa günün listesini anında, o da yoksa hazırlayarak gösterir."""
        if self.popup is not None and self.popup.isVisible():
            self.popup.show_at_corner()
            return
        now = self.clock()
        if self.today is not None and self.today[0] == now.date():
            self._show(self.today[1], now)
            return
        if not self.busy:
            self._show_status("Bülten hazırlanıyor…", now)
        self.start("manual")

    def refresh(self) -> None:
        if self.popup is not None:
            self.popup.set_busy(True)
        self.start("refresh")

    def mute_today(self) -> None:
        today = self.clock().date()
        self.state = replace(self.state, muted_on=today)
        self.store.setValue("muted_on", today.isoformat())
        log.info("Bugünlük susturuldu")

    def start(self, trigger: Trigger) -> None:
        if self.busy:
            return
        self.busy = True
        now = self.clock()
        log.info("Bülten hazırlanıyor (%s)", trigger)

        def job() -> None:
            started = time.perf_counter()
            try:
                digest = self.build(now, trigger == "refresh")
                _log_digest(digest, time.perf_counter() - started)
                self.digest_ready.emit(digest, trigger)
            except Exception as exc:
                log.exception("Bülten kurulamadı")
                self.digest_failed.emit(f"{type(exc).__name__}: {exc}", trigger)

        self.background(job)

    def _on_ready(self, digest: Digest, trigger: Trigger) -> None:
        self.busy = False
        now = self.clock()
        offline = bool(digest.fetch_results) and all(r.status == "error" for r in digest.fetch_results)
        if offline and not digest.item_ids:
            self._schedule_retry(now, "Haber kaynaklarına ulaşılamadı")
            self._report_manual_failure(trigger, "Haber kaynaklarına ulaşılamadı. Biraz sonra yeniden denenecek.")
            return

        self.failures = 0
        self.retry_at = None
        self.db.record_run("auto" if trigger == "auto" else "manual", now, digest.item_ids)
        if trigger == "auto":
            self.state = replace(self.state, last_auto_date=now.date())
        self.today = (now.date(), digest)
        self._show(digest, now)

    def _on_failed(self, message: str, trigger: Trigger) -> None:
        self.busy = False
        self._schedule_retry(self.clock(), message)
        self._report_manual_failure(trigger, "Bülten hazırlanamadı. Biraz sonra yeniden denenecek.")

    def _report_manual_failure(self, trigger: Trigger, message: str) -> None:
        if trigger == "auto":
            return
        if self.popup is not None and self.popup.isVisible():
            if self.popup.sections_loaded:
                self.popup.set_busy(False)
                self.notify(message)
            else:
                self.popup.set_status(message)
        else:
            self.notify(message)

    def _schedule_retry(self, now: datetime, reason: str) -> None:
        self.failures += 1
        settings = self._settings()
        delays = settings.fetch.retry_delays_seconds if settings else (60,)
        delay = next_retry_delay(self.failures, delays) or delays[-1]
        self.retry_at = now + timedelta(seconds=delay)
        log.warning("%s; %s sn sonra yeniden denenecek", reason, delay)

    def _show(self, digest: Digest, now: datetime) -> None:
        ids = digest.item_ids
        rows = rows_from_digest(digest, now, self.db.feedback_ids(ids, "opened"), self.db.saved_ids(ids))
        popup = Popup(rows, now, stored_mode())
        self._replace_popup(popup)
        self._record_feedback(popup, ids)

    def _record_feedback(self, popup: Popup, shown_ids: list[int]) -> None:
        """Eylemleri feedback tablosuna yazar; dokunulmadan kapatılan haberler dismissed sayılır."""
        touched: set[int] = set()

        def record(action: FeedbackAction) -> Callable[[int], None]:
            def handler(item_id: int) -> None:
                touched.add(item_id)
                self.db.add_feedback([item_id], action, self.clock())
            return handler

        popup.opened.connect(record("opened"))
        popup.saved.connect(record("saved"))
        popup.unsaved.connect(record("unsaved"))
        popup.not_interested.connect(record("not_interested"))
        popup.saved_list_requested.connect(lambda: popup.show_saved(self._saved_rows()))
        popup.dismissed.connect(
            lambda: self.db.add_feedback([i for i in shown_ids if i not in touched], "dismissed", self.clock())
        )

    def _saved_rows(self) -> list[tuple[Row, datetime]]:
        now = self.clock()
        entries = self.db.saved_items()
        opened = self.db.feedback_ids([item.id for item, _, _ in entries], "opened")
        return [
            (
                Row(
                    item_id=item.id,
                    title=item.title,
                    url=item.canonical_url,
                    source=item.source_id,
                    also=0,
                    hours=int((now - (item.published_at or item.fetched_at)).total_seconds() // 3600),
                    opened=item.id in opened,
                    saved=True,
                    note=" · ".join(filter(None, [item.source_id, SECTION_TITLES.get(category)])),
                ),
                saved_at.astimezone(now.tzinfo),
            )
            for item, saved_at, category in entries
        ]

    def _show_status(self, text: str, now: datetime) -> None:
        self._replace_popup(Popup(None, now, stored_mode(), status=text))

    def _replace_popup(self, popup: Popup) -> None:
        if self.popup is not None:
            self.popup.dismissed.disconnect()
            self.popup.close()
        popup.mode_changed.connect(remember_mode)
        popup.refresh_requested.connect(self.refresh)
        popup.dismissed.connect(lambda: setattr(self, "popup", None))
        self.popup = popup
        popup.show_at_corner()

    def _settings(self) -> Settings | None:
        try:
            settings = self.load()
        except ConfigError as exc:
            if str(exc) != self.config_error:
                self.config_error = str(exc)
                self.notify(f"Ayar hatası: {exc}")
            return None
        self.config_error = None
        return settings


def _log_digest(digest: Digest, seconds: float) -> None:
    counts = ", ".join(f"{category} {len(rows)}" for category, rows in digest.sections.items())
    log.info("Bülten hazır: %s (aday %d, %.1f sn)", counts, digest.candidates, seconds)
    for result in digest.fetch_results:
        if result.status == "error":
            log.warning("Kaynak çekilemedi: %s (%s)", result.source_id, result.error)


def _build_from_disk(now: datetime, fresh_only: bool) -> Digest:
    """Arka plan thread'inde çalışır; SQLite bağlantısı thread'ler arasında paylaşılmadığı için kendi bağlantısını açar."""
    with Database() as db:
        return build_digest(db, load_settings(), load_sources(), now=now, fresh_only=fresh_only)


def _stored_date(store: QSettings, key: str) -> date | None:
    value = store.value(key)
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def tray_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#2f6fb0"))
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)
    painter.setPen(QColor("#ffffff"))
    painter.setFont(QFont("Segoe UI Variable Display", 30, QFont.Weight.DemiBold))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "P")
    painter.end()
    return QIcon(pixmap)


def main() -> int:
    app = QApplication(sys.argv)
    if notify_running_instance():
        log.info("Pigeon zaten çalışıyor; o kopyaya göster dendi")
        return 0
    app.setQuitOnLastWindowClosed(False)
    qInstallMessageHandler(_qt_message)
    log.info("Pigeon başladı")

    pigeon = Pigeon()
    server = InstanceServer(pigeon.show_now)

    tray = QSystemTrayIcon(tray_icon(), app)
    tray.setToolTip("Pigeon")
    pigeon.notify = lambda message: tray.showMessage("Pigeon", message, QSystemTrayIcon.MessageIcon.Information)

    menu = QMenu()
    actions = [
        ("Bülteni göster", pigeon.show_now),
        ("Bugünlük sustur", pigeon.mute_today),
        ("Ayar klasörünü aç", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(CONFIG_DIR)))),
        (None, None),
        ("Çıkış", app.quit),
    ]
    for text, handler in actions:
        if text is None:
            menu.addSeparator()
            continue
        action = QAction(text, menu)
        action.triggered.connect(handler)
        menu.addAction(action)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: pigeon.show_now() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
    )
    tray.show()

    timer = QTimer(app)
    timer.timeout.connect(pigeon.tick)
    timer.start(TICK_MS)
    QTimer.singleShot(0, pigeon.tick)

    code = app.exec()
    log.info("Pigeon kapanıyor")
    server.close()
    pigeon.db.close()
    return code


def _qt_message(mode: QtMsgType, context, message: str) -> None:
    level = logging.DEBUG if mode in (QtMsgType.QtDebugMsg, QtMsgType.QtInfoMsg) else logging.WARNING
    logging.getLogger("qt").log(level, message)

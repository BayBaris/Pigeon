import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import subprocess
import sys
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from datetime import time as day_time

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from app.classify.base import Classification
from app.config import load_settings
from app.desktop import InstanceServer, notify_running_instance
from app.fetch.rss import FetchResult
from app.main import Pigeon
from app.models import FetchedEntry
from app.pipeline.digest import Digest
from app.pipeline.rank import RankedItem
from app.scheduler import Decision
from app.store.db import Database, SourceState

LOCAL = timezone(timedelta(hours=3))


def window_settings():
    """Depodaki varsayılan saat değişse de testler 11:00–12:00 penceresiyle çalışır."""
    return replace(load_settings(include_local=False), window_start=day_time(11, 0), window_end=day_time(12, 0))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class Clock:
    def __init__(self, clock: str) -> None:
        self.now = datetime(2026, 12, 1, tzinfo=LOCAL)
        self.set(clock)

    def set(self, clock: str) -> None:
        hour, minute = map(int, clock.split(":"))
        self.now = self.now.replace(hour=hour, minute=minute)

    def __call__(self) -> datetime:
        return self.now


class Builder:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.calls = 0
        self.offline = False
        self.error: Exception | None = None
        self.fresh: list[bool] = []

    def __call__(self, now: datetime, fresh_only: bool = False) -> Digest:
        self.calls += 1
        self.fresh.append(fresh_only)
        if self.error:
            raise self.error
        status = "error" if self.offline else "ok"
        results = [FetchResult("example", status, SourceState("example"))]
        if self.offline:
            return Digest({"game": [], "engineering": [], "ai": []}, 0, "rules 1", results)
        self.db.add_entries([FetchedEntry("example", f"https://a.example/{self.calls}", "Başlık", None, now, now)])
        item = self.db.items_since(now - timedelta(days=1))[0]
        ranked = RankedItem(item, Classification("game", (), 0.5, ()), 0.5)
        return Digest({"game": [ranked], "engineering": [], "ai": []}, 1, "rules 1", results)


@pytest.fixture
def parts(app, tmp_path):
    db = Database(tmp_path / "pigeon.db")
    store = QSettings(str(tmp_path / "pigeon.ini"), QSettings.Format.IniFormat)
    yield db, store, Builder(db)
    db.close()


def pigeon(parts, clock: Clock, fullscreen: bool = False) -> Pigeon:
    db, store, builder = parts
    flags = {"fullscreen": fullscreen}
    instance = Pigeon(
        clock=clock,
        fullscreen=lambda: flags["fullscreen"],
        build=builder,
        background=lambda job: job(),
        database=db,
        settings_store=store,
        load=window_settings,
    )
    instance.flags = flags
    return instance


def close(instance: Pigeon) -> None:
    if instance.popup is not None:
        instance.popup.close()


def testWaitsBeforeWindow(parts):
    instance = pigeon(parts, Clock("10:30"))

    assert instance.tick() is Decision.WAIT
    assert parts[2].calls == 0


def testShowsOnceInWindow(parts):
    clock = Clock("11:05")
    instance = pigeon(parts, clock)

    assert instance.tick() is Decision.SHOW
    clock.set("11:06")
    assert instance.tick() is Decision.DONE
    assert parts[2].calls == 1
    assert instance.popup is not None and instance.popup.isVisible()
    assert parts[0].last_auto_run_date() == clock.now.date()
    close(instance)


def testFullscreenDeferralShowsAfterWindow(parts):
    clock = Clock("11:05")
    instance = pigeon(parts, clock, fullscreen=True)

    assert instance.tick() is Decision.DEFER
    clock.set("12:30")
    assert instance.tick() is Decision.DEFER
    instance.flags["fullscreen"] = False
    assert instance.tick() is Decision.SHOW
    close(instance)


def testOfflineRetriesWithGrowingDelay(parts):
    clock = Clock("11:05")
    instance = pigeon(parts, clock)
    parts[2].offline = True

    instance.tick()
    first_retry = instance.retry_at
    clock.set("11:05")
    assert instance.tick() is None
    clock.now = first_retry
    instance.tick()

    assert first_retry == datetime(2026, 12, 1, 11, 6, tzinfo=LOCAL)
    assert instance.retry_at - first_retry == timedelta(seconds=300)
    assert parts[0].last_auto_run_date() is None


def testRecoversAfterNetworkReturns(parts):
    clock = Clock("11:05")
    instance = pigeon(parts, clock)
    parts[2].offline = True
    instance.tick()
    parts[2].offline = False
    clock.now = instance.retry_at

    assert instance.tick() is Decision.SHOW
    assert instance.failures == 0
    close(instance)


def testBuildErrorDoesNotCrash(parts):
    instance = pigeon(parts, Clock("11:05"))
    parts[2].error = RuntimeError("bozuk")

    instance.tick()

    assert instance.busy is False
    assert instance.retry_at is not None


def testMuteLastsForTheDayAndSurvivesRestart(parts):
    clock = Clock("10:00")
    pigeon(parts, clock).mute_today()
    clock.set("11:05")

    restarted = pigeon(parts, clock)

    assert restarted.tick() is Decision.DONE
    assert parts[2].calls == 0


def testManualShowKeepsAutoShowDue(parts):
    clock = Clock("09:00")
    instance = pigeon(parts, clock)

    instance.show_now()
    clock.set("11:05")

    assert parts[0].last_auto_run_date() is None
    assert instance.tick() is Decision.SHOW
    close(instance)


def testReopeningSameDayReusesList(parts):
    clock = Clock("11:05")
    instance = pigeon(parts, clock)
    instance.tick()
    close(instance)

    instance.show_now()

    assert parts[2].calls == 1
    assert instance.popup is not None and instance.popup.sections_loaded
    close(instance)


def testRefreshAsksForUnseenItems(parts):
    clock = Clock("11:05")
    instance = pigeon(parts, clock)
    instance.tick()

    instance.refresh()

    assert parts[2].fresh == [False, True]
    close(instance)


def testFirstManualShowSaysItIsPreparing(parts):
    db, store, builder = parts
    jobs = []
    instance = Pigeon(
        clock=Clock("09:00"), fullscreen=lambda: False, build=builder, background=jobs.append,
        database=db, settings_store=store, load=window_settings,
    )

    instance.show_now()
    preparing = instance.popup
    assert preparing is not None and not preparing.sections_loaded
    jobs.pop()()

    assert instance.popup is not preparing and instance.popup.sections_loaded
    close(instance)


def testOfflineManualShowExplainsInPopup(parts):
    instance = pigeon(parts, Clock("09:00"))
    parts[2].offline = True

    instance.show_now()

    assert "ulaşılamadı" in instance.popup.status
    close(instance)


SECOND_LAUNCH = """
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QCoreApplication
app = QCoreApplication([])
from app.desktop import notify_running_instance
print(notify_running_instance(sys.argv[1]))
"""


def testSecondLaunchAsksFirstToShow(app):
    name = f"pigeon-test-{uuid.uuid4().hex}"
    shown = []
    server = InstanceServer(lambda: shown.append(True), name)

    second = subprocess.Popen([sys.executable, "-c", SECOND_LAUNCH, name], stdout=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 10
    while second.poll() is None and time.monotonic() < deadline:
        app.processEvents()
    server.close()

    assert second.stdout.read().strip() == "True"
    assert shown == [True]


def testNoRunningInstanceMeansFirstLaunch(app):
    assert notify_running_instance(f"pigeon-test-{uuid.uuid4().hex}") is False


def feedback(db: Database, action: str) -> set[int]:
    return db.feedback_ids(range(1, 100), action)


def testPopupActionsAreRecorded(parts, monkeypatch):
    monkeypatch.setattr("app.ui.popup.QDesktopServices.openUrl", lambda url: True)
    db = parts[0]
    instance = pigeon(parts, Clock("11:05"))
    instance.tick()
    row = instance.popup.sections["game"][0]

    instance.popup._open(row)
    instance.popup._toggle_save(instance.popup.sections["game"][0])
    instance.popup.close()

    assert feedback(db, "opened") == feedback(db, "saved") == {row.item_id}
    assert feedback(db, "dismissed") == set()


def testUntouchedItemsCountAsDismissed(parts):
    instance = pigeon(parts, Clock("11:05"))
    instance.tick()
    shown = instance.popup.sections["game"][0].item_id

    instance.popup.close()

    assert feedback(parts[0], "dismissed") == {shown}


def testReopenRemembersReadAndSaved(parts, monkeypatch):
    monkeypatch.setattr("app.ui.popup.QDesktopServices.openUrl", lambda url: True)
    instance = pigeon(parts, Clock("11:05"))
    instance.tick()
    instance.popup._open(instance.popup.sections["game"][0])
    instance.popup._toggle_save(instance.popup.sections["game"][0])
    instance.popup.close()

    instance.show_now()
    row = instance.popup.sections["game"][0]

    assert (row.opened, row.saved) == (True, True)
    instance.popup.saved_list_requested.emit()
    assert [r.item_id for r, _ in instance.popup.saved_entries] == [row.item_id]
    close(instance)


def testDecisionIsLoggedOnlyWhenItChanges(parts, caplog):
    clock = Clock("10:58")
    instance = pigeon(parts, clock)

    with caplog.at_level("INFO", logger="app.main"):
        instance.tick()
        clock.set("10:59")
        instance.tick()
        clock.set("11:00")
        instance.tick()

    decisions = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Zamanlayıcı")]
    assert decisions == ["Zamanlayıcı kararı: wait", "Zamanlayıcı kararı: show"]
    assert any(r.getMessage().startswith("Bülten hazır:") for r in caplog.records)
    close(instance)


def testFailingSourceIsLogged(parts, caplog):
    parts[2].offline = True
    instance = pigeon(parts, Clock("11:05"))

    with caplog.at_level("WARNING", logger="app.main"):
        instance.tick()

    assert any("Kaynak çekilemedi: example" in r.getMessage() for r in caplog.records)

from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.scheduler import DayState, Decision, decide
from app.store.db import Database

TODAY = date(2026, 12, 1)
YESTERDAY = TODAY - timedelta(days=1)


def at(clock: str, state: DayState = DayState(None), *, after_window="tray", fullscreen=False) -> Decision:
    hour, minute = map(int, clock.split(":"))
    return decide(
        datetime(2026, 12, 1, hour, minute),
        state,
        window_start=time(11, 0),
        window_end=time(12, 0),
        after_window=after_window,
        fullscreen=fullscreen,
    )


@pytest.mark.parametrize(
    ("clock", "expected"),
    [("08:30", Decision.WAIT), ("10:59", Decision.WAIT), ("11:00", Decision.SHOW), ("11:59", Decision.SHOW),
     ("12:00", Decision.SKIP), ("18:00", Decision.SKIP)],
)
def testWindowDecidesFirstShow(clock, expected):
    assert at(clock, DayState(YESTERDAY)) == expected


@pytest.mark.parametrize("clock", ["08:00", "11:30", "15:00"])
def testSecondAutoShowSameDayIsDone(clock):
    assert at(clock, DayState(TODAY)) == Decision.DONE


def testMutedDayIsDone():
    assert at("11:30", DayState(YESTERDAY, muted_on=TODAY)) == Decision.DONE
    assert at("11:30", DayState(YESTERDAY, muted_on=YESTERDAY)) == Decision.SHOW


def testLateLoginCanShowWhenConfigured():
    assert at("14:00", after_window="show") == Decision.SHOW


def testLateShowWaitsOutFullscreen():
    assert at("14:00", after_window="show", fullscreen=True) == Decision.DEFER


def testLateShowHappensOncePerDay():
    assert at("14:00", DayState(TODAY), after_window="show") == Decision.DONE


def testFullscreenDefersInsideWindow():
    assert at("11:10", fullscreen=True) == Decision.DEFER


def testDeferredShowWaitsOutFullscreen():
    deferred = DayState(YESTERDAY, deferred_on=TODAY)

    assert at("12:40", deferred, fullscreen=True) == Decision.DEFER
    assert at("13:05", deferred) == Decision.SHOW


def testYesterdaysDeferralDoesNotCarryOver():
    assert at("13:05", DayState(YESTERDAY, deferred_on=YESTERDAY)) == Decision.SKIP


def testWakeFromSleepInsideWindowShows():
    assert at("11:45", DayState(YESTERDAY)) == Decision.SHOW


def testOnlyAutoRunsCountForToday(tmp_path):
    with Database(tmp_path / "pigeon.db") as db:
        db.record_run("manual", datetime(2026, 12, 1, 8, 0, tzinfo=UTC), [])
        assert db.last_auto_run_date() is None

        db.record_run("auto", datetime(2026, 11, 30, 9, 0, tzinfo=UTC), [])
        db.record_run("auto", datetime(2026, 12, 1, 9, 0, tzinfo=UTC), [])
        assert db.last_auto_run_date() == datetime(2026, 12, 1, 9, 0, tzinfo=UTC).astimezone().date()

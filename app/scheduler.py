"""Otomatik gösterimin zamanı: saatten, günün durumundan ve tam ekrandan karar çıkarır."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from enum import Enum

from app.config import AfterWindow


class Decision(Enum):
    SHOW = "show"
    WAIT = "wait"
    DEFER = "defer"
    SKIP = "skip"
    DONE = "done"


@dataclass(frozen=True)
class DayState:
    """Hatırlananlar: son otomatik gösterim, tam ekranla erteleme ve susturma tarihi."""

    last_auto_date: date | None
    deferred_on: date | None = None
    muted_on: date | None = None


def decide(
    now: datetime,
    state: DayState,
    *,
    window_start: time,
    window_end: time,
    after_window: AfterWindow,
    fullscreen: bool,
) -> Decision:
    """Dakikada bir çağrılır; now yerel saattir.

    SHOW: şimdi göster. WAIT: pencere gelmedi. DEFER: tam ekran açık, sonra yeniden sor.
    SKIP: pencere bugün kaçtı, tepside bekle. DONE: bugün gösterildi ya da susturuldu.
    Pencere içinde tam ekran yüzünden ertelenen gösterim, pencere bittikten sonra da tam ekran
    kapanınca yapılır; kaçırılmış sayılmaz.
    """
    today = now.date()
    if today in (state.last_auto_date, state.muted_on):
        return Decision.DONE

    clock = now.time()
    if clock < window_start:
        return Decision.WAIT

    in_window = clock < window_end
    if in_window or after_window == "show" or state.deferred_on == today:
        return Decision.DEFER if fullscreen else Decision.SHOW
    return Decision.SKIP

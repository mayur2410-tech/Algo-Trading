"""Reads stored candles as pages, and says what is missing and why."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CandleRow, ImportDay
from app.market_data.aggregation import Bar, MinuteBar, Slot, build_bar, slots
from app.market_data.models import CandleStatus, Timeframe
from app.market_data.sessions import MINUTE, SessionCalendar

MAX_MINUTES = 20_000  # stored candles read for one page, whatever its timeframe


class GapReason(StrEnum):
    NOT_IMPORTED = "not_imported"  # we have not asked the provider yet
    NO_DATA = "no_data"  # the provider had nothing: no trades, or its own gap
    CONFLICT = "conflict"  # the provider contradicted itself, so nothing was stored


@dataclass(slots=True)
class Gap:
    """Consecutive tradable minutes without data. `end` is exclusive."""

    start: datetime
    end: datetime
    reason: GapReason

    @property
    def minutes(self) -> int:
        return (self.end - self.start) // MINUTE


@dataclass(frozen=True, slots=True)
class CandlePage:
    bars: Sequence[Bar]
    gaps: Sequence[Gap]
    disputed: Sequence[datetime]  # stored minutes the provider later contradicted
    next_start: datetime | None  # pass as `start` to continue

    @property
    def complete(self) -> bool:
        return not self.gaps and not self.disputed


async def read_candles(
    db: AsyncSession,
    calendar: SessionCalendar,
    instrument_id: str,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    *,
    limit: int,
    now: datetime,
) -> CandlePage:
    """Candles with start <= open time < end that have closed by `now`.

    A page covers up to `limit` slots, including empty ones, so it can hold fewer candles.
    `calendar` must be the one for this instrument.
    """
    page: list[Slot] = []
    minutes_read, next_start = 0, None
    for slot in slots(calendar, timeframe, start, end):
        if slot.close_time > now:
            break
        minutes_read += (slot.close_time - slot.open_time) // MINUTE
        if len(page) == limit or minutes_read > MAX_MINUTES:
            next_start = slot.open_time
            break
        page.append(slot)
    if not page:
        return CandlePage((), (), (), None)

    first, last = page[0].open_time, page[-1].close_time
    stored = await _load_minutes(db, instrument_id, first, last)
    days = await _load_days(
        db, instrument_id, calendar.local_date(first), calendar.local_date(last)
    )

    bars: list[Bar] = []
    gaps: list[Gap] = []
    disputed: list[datetime] = []
    for slot in page:
        record = days.get(calendar.local_date(slot.open_time))
        waiting = False
        for minute in slot.minutes:
            contradicted = record is not None and minute in record.conflicts
            if minute in stored:
                if contradicted:
                    disputed.append(minute)
                continue
            if record is None or minute >= record.covered_until:
                reason, waiting = GapReason.NOT_IMPORTED, True
            else:
                reason = GapReason.CONFLICT if contradicted else GapReason.NO_DATA
            if gaps and gaps[-1].end == minute and gaps[-1].reason is reason:
                gaps[-1].end += MINUTE
            else:
                gaps.append(Gap(minute, minute + MINUTE, reason))
        # Part of this slot is still to come, so its values could change.
        if not waiting and (bar := build_bar(slot, stored)) is not None:
            bars.append(bar)
    return CandlePage(bars, gaps, disputed, next_start)


async def _load_minutes(
    db: AsyncSession, instrument_id: str, start: datetime, end: datetime
) -> dict[datetime, MinuteBar]:
    rows = await db.execute(
        select(
            CandleRow.open_time,
            CandleRow.open,
            CandleRow.high,
            CandleRow.low,
            CandleRow.close,
            CandleRow.volume,
            CandleRow.status,
        ).where(
            CandleRow.instrument_id == instrument_id,
            CandleRow.open_time >= start,
            CandleRow.open_time < end,
        )
    )
    return {
        at: MinuteBar(opened, high, low, closed, volume, CandleStatus(status))
        for at, opened, high, low, closed, volume, status in rows
    }


@dataclass(frozen=True, slots=True)
class _Day:
    covered_until: datetime
    conflicts: frozenset[datetime]


async def _load_days(
    db: AsyncSession, instrument_id: str, first: date, last: date
) -> dict[date, _Day]:
    rows = await db.execute(
        select(ImportDay.day, ImportDay.covered_until, ImportDay.conflicts).where(
            ImportDay.instrument_id == instrument_id, ImportDay.day.between(first, last)
        )
    )
    return {day: _Day(until, frozenset(conflicts)) for day, until, conflicts in rows}

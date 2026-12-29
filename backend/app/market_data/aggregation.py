"""Builds larger candles from 1-minute candles. Slots start at the session open."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.market_data.models import CandleStatus, Timeframe
from app.market_data.sessions import MINUTE, SessionCalendar


@dataclass(frozen=True, slots=True)
class MinuteBar:
    """The stored values of one settled 1-minute candle."""

    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    status: CandleStatus


@dataclass(frozen=True, slots=True)
class Slot:
    """The time one candle covers. The last slot of a session is short if time runs out."""

    open_time: datetime
    close_time: datetime

    @property
    def minutes(self) -> list[datetime]:
        count = (self.close_time - self.open_time) // MINUTE
        return [self.open_time + MINUTE * index for index in range(count)]


@dataclass(frozen=True, slots=True)
class Bar(MinuteBar):
    open_time: datetime
    close_time: datetime
    minutes: int  # 1-minute candles found
    expected_minutes: int

    @property
    def complete(self) -> bool:
        return self.minutes == self.expected_minutes


def slots(
    calendar: SessionCalendar, timeframe: Timeframe, start: datetime, end: datetime
) -> Iterator[Slot]:
    """Every slot with start <= open time < end."""
    for day in calendar.days_between(start, end):
        for session in calendar.sessions_on(day):
            opened = session.open
            while opened < session.close:
                closed = min(opened + timeframe.duration, session.close)
                if start <= opened < end:
                    yield Slot(opened, closed)
                opened = closed


def build_bar(slot: Slot, minutes: Mapping[datetime, MinuteBar]) -> Bar | None:
    """None when no minute of the slot has data. Missing minutes are counted, never filled."""
    expected = slot.minutes
    found = [minutes[at] for at in expected if at in minutes]
    if not found:
        return None
    corrected = any(item.status is CandleStatus.CORRECTED for item in found)
    return Bar(
        open_time=slot.open_time,
        close_time=slot.close_time,
        open=found[0].open,
        high=max(item.high for item in found),
        low=min(item.low for item in found),
        close=found[-1].close,
        volume=sum(item.volume for item in found),
        status=CandleStatus.CORRECTED if corrected else CandleStatus.FINAL,
        minutes=len(found),
        expected_minutes=len(expected),
    )

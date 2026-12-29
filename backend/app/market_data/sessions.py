"""Exchange sessions. Holidays and special sessions are data, never inferred."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from importlib.resources import files
from itertools import pairwise
from typing import Annotated, NamedTuple, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.market_data.models import Instrument

MINUTE = timedelta(minutes=1)


class CalendarOutOfRange(LookupError):
    """The calendar holds no information for this date, so it must not be guessed."""


class Session(NamedTuple):
    """UTC instants; `close` is exclusive."""

    open: datetime
    close: datetime


class Window(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    open: time
    close: time

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.open >= self.close:
            raise ValueError("A session must open before it closes")
        if any(t.second or t.microsecond or t.tzinfo for t in (self.open, self.close)):
            raise ValueError("Session times are whole minutes in the exchange time zone")
        return self


class DatedWindow(Window):
    """Hours that applied from `first` to `last`, both included."""

    first: date
    last: date


class SessionCalendar(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    version: str
    timezone: str
    valid_from: date
    valid_to: date
    regular: Window
    holidays: frozenset[date] = frozenset()
    # Replaces the normal rule for that date, including on weekends and holidays.
    special: dict[date, Annotated[list[Window], Field(min_length=1)]] = {}
    # Periods when closing-auction instruments stopped normal trading at another time.
    closing_auction_hours: tuple[DatedWindow, ...] = ()
    closing_auction_special: dict[date, Annotated[list[Window], Field(min_length=1)]] = {}
    closing_auction: bool = False  # which kind of instrument this copy describes

    @model_validator(mode="after")
    def check(self) -> Self:
        ZoneInfo(self.timezone)
        for day in (*self.holidays, *self.special):
            if not self.valid_from <= day <= self.valid_to:
                raise ValueError(f"{day} is outside the calendar's validity")
        if not self.closing_auction_special.keys() <= self.special.keys():
            raise ValueError("Closing auction exceptions must be on special days")
        for windows in (*self.special.values(), *self.closing_auction_special.values()):
            if any(a.close > b.open for a, b in pairwise(windows)):
                raise ValueError("Special sessions must be in order and not overlap")
        if any(period.first > period.last for period in self.closing_auction_hours) or any(
            a.last >= b.first for a, b in pairwise(self.closing_auction_hours)
        ):
            raise ValueError("Closing auction periods must be in order and not overlap")
        return self

    def for_instrument(self, instrument: Instrument) -> Self:
        """The calendar to check this instrument's candles against."""
        return self.model_copy(update={"closing_auction": instrument.closing_auction})

    def _normal_hours(self, day: date) -> Window:
        if self.closing_auction:
            for period in self.closing_auction_hours:
                if period.first <= day <= period.last:
                    return period
        return self.regular

    def local_date(self, instant: datetime) -> date:
        if instant.tzinfo is None:
            raise ValueError("Times must include a time zone")
        return instant.astimezone(ZoneInfo(self.timezone)).date()

    def sessions_on(self, day: date) -> tuple[Session, ...]:
        if not self.valid_from <= day <= self.valid_to:
            raise CalendarOutOfRange(f"{self.name} does not cover {day}")
        if day in self.special:
            windows = self.special[day]
            if self.closing_auction:
                windows = self.closing_auction_special.get(day, windows)
        elif day.weekday() >= 5 or day in self.holidays:
            return ()
        else:
            windows = [self._normal_hours(day)]
        zone = ZoneInfo(self.timezone)
        return tuple(
            Session(
                datetime.combine(day, window.open, zone).astimezone(UTC),
                datetime.combine(day, window.close, zone).astimezone(UTC),
            )
            for window in windows
        )

    def is_open(self, instant: datetime) -> bool:
        sessions = self.sessions_on(self.local_date(instant))
        return any(session.open <= instant < session.close for session in sessions)

    def minutes_on(self, day: date) -> Iterator[datetime]:
        for session in self.sessions_on(day):
            minute = session.open
            while minute < session.close:
                yield minute
                minute += MINUTE

    def minutes_between(self, start: datetime, end: datetime) -> Iterator[datetime]:
        """Open times of every tradable minute with start <= open time < end."""
        for day in self.days_between(start, end):
            for minute in self.minutes_on(day):
                if start <= minute < end:
                    yield minute

    def days_between(self, start: datetime, end: datetime) -> Iterator[date]:
        """Local dates touched by the range, trading days or not."""
        # The end is exclusive, so an end at local midnight does not touch the new date.
        day, last = self.local_date(start), self.local_date(end - timedelta.resolution)
        while day <= last:
            yield day
            day += timedelta(days=1)


def synthetic_calendar() -> SessionCalendar:
    """Test calendar with invented holidays. Not the official NSE calendar."""
    return _load("synthetic_calendar.json")


def nse_calendar() -> SessionCalendar:
    """Draft NSE calendar. Not used by any source until the owner has checked it."""
    return _load("nse_calendar.json")


def _load(name: str) -> SessionCalendar:
    data = files("app.market_data").joinpath("data", name).read_text("utf-8")
    return SessionCalendar.model_validate_json(data)

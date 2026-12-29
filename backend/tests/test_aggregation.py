from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.market_data.aggregation import MinuteBar, Slot, build_bar, slots
from app.market_data.clock import SimulatedClock
from app.market_data.models import CandleStatus, Timeframe
from app.market_data.provider import InvalidRequest
from app.market_data.sessions import SessionCalendar, nse_calendar, synthetic_calendar
from app.market_data.sources import SOURCES
from app.market_data.synthetic import INSTRUMENTS, SyntheticProvider

IST = timezone(timedelta(hours=5, minutes=30))
CALENDAR = synthetic_calendar()
AUCTION, ORDINARY = INSTRUMENTS[0], INSTRUMENTS[1]
MINUTE = timedelta(minutes=1)


def ist(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=IST)


def clocks(timeframe: str, day: str, calendar: SessionCalendar = CALENDAR) -> list[str]:
    found = slots(calendar, Timeframe(timeframe), ist(day, "00:00"), ist(day, "23:59"))
    return [
        f"{s.open_time.astimezone(IST):%H:%M}-{s.close_time.astimezone(IST):%H:%M}" for s in found
    ]


def bar(o: str, h: str, low: str, c: str, volume: int, status=CandleStatus.FINAL) -> MinuteBar:
    return MinuteBar(Decimal(o), Decimal(h), Decimal(low), Decimal(c), volume, status)


# --- Which times a larger candle covers ---


def test_hours_start_at_the_session_open_and_the_last_is_short():
    assert clocks("1h", "2026-12-29") == [
        "09:15-10:15", "10:15-11:15", "11:15-12:15", "12:15-13:15", "13:15-14:15",
        "14:15-15:15", "15:15-15:30",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("timeframe", "count"),
    [("1m", 375), ("3m", 125), ("5m", 75), ("10m", 38), ("15m", 25), ("30m", 13), ("1h", 7)],
)
def test_slots_cover_every_minute_exactly_once(timeframe, count):
    day = "2026-12-29"
    found = list(slots(CALENDAR, Timeframe(timeframe), ist(day, "00:00"), ist(day, "23:59")))
    assert len(found) == count
    minutes = [minute for slot in found for minute in slot.minutes]
    assert minutes == list(CALENDAR.minutes_on(date(2026, 12, 29)))


def test_candles_never_span_a_break_between_sessions():
    assert clocks("30m", "2026-11-21") == [
        "09:15-09:45", "09:45-10:00", "11:30-12:00", "12:00-12:30",
    ]  # fmt: skip


def test_start_is_included_and_end_is_not():
    found = slots(CALENDAR, Timeframe.M5, ist("2026-12-29", "09:16"), ist("2026-12-29", "09:25"))
    assert [s.open_time for s in found] == [ist("2026-12-29", "09:20")]


# --- Closing hours that changed over time ---


@pytest.mark.parametrize(
    ("day", "auction_close", "ordinary_close"),
    [
        ("2026-07-31", "15:30", "15:30"),
        ("2026-08-03", "15:15", "15:30"),
        ("2026-12-04", "15:15", "15:30"),
        ("2026-12-07", "15:30", "15:30"),
    ],
)
def test_closing_auction_instruments_follow_their_dated_hours(day, auction_close, ordinary_close):
    for item, close in ((AUCTION, auction_close), (ORDINARY, ordinary_close)):
        assert clocks("15m", day, CALENDAR.for_instrument(item))[-1].endswith(close)


def test_special_days_and_holidays_apply_to_every_instrument():
    for item in (AUCTION, ORDINARY):
        calendar = CALENDAR.for_instrument(item)
        assert clocks("1h", "2026-11-21", calendar) == ["09:15-10:00", "11:30-12:30"]
        assert clocks("1h", "2026-11-18", calendar) == []


@pytest.mark.parametrize(
    "periods",
    [
        [("2026-09-01", "2026-08-01")],
        [("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-10-01")],
    ],
)
def test_unclear_closing_periods_are_refused(periods):
    hours = [{"first": a, "last": b, "open": "09:15", "close": "15:15"} for a, b in periods]
    with pytest.raises(ValidationError):
        SessionCalendar.model_validate(
            CALENDAR.model_dump(mode="json") | {"closing_auction_hours": hours}
        )


async def test_synthetic_data_respects_each_instruments_hours():
    clock = SimulatedClock(ist("2026-11-16", "15:13"))
    provider = SyntheticProvider(CALENDAR, clock)
    await provider.connect()
    last: dict[str, datetime] = {}
    async for update in provider.subscribe([AUCTION.id, ORDINARY.id]):
        at = getattr(update, "open_time", None)
        if at is None:
            continue
        if at >= ist("2026-11-16", "15:20"):
            break
        last[update.instrument_id] = at
    assert last[AUCTION.id] == ist("2026-11-16", "15:14")
    assert last[ORDINARY.id] == ist("2026-11-16", "15:19")


async def test_provider_refuses_timeframes_it_does_not_supply():
    provider = SyntheticProvider(CALENDAR, SimulatedClock(ist("2026-12-29", "12:00")))
    await provider.connect()
    with pytest.raises(InvalidRequest):
        await provider.fetch_candles(
            AUCTION.id, Timeframe.M5, ist("2026-12-28", "09:15"), ist("2026-12-28", "15:30")
        )


# --- Values ---

OPEN = datetime(2026, 12, 29, 3, 45, tzinfo=UTC)
SLOT = Slot(OPEN, OPEN + 3 * MINUTE)
MINUTES = {
    OPEN: bar("100", "102", "99", "101", 10),
    OPEN + MINUTE: bar("101", "105", "100", "104", 20),
    OPEN + 2 * MINUTE: bar("104", "104", "97", "98", 30),
}


def test_values_combine_first_highest_lowest_last_and_sum():
    built = build_bar(SLOT, MINUTES)
    assert (built.open, built.high, built.low, built.close) == (100, 105, 97, 98)
    assert built.volume == 60
    assert built.complete and built.status is CandleStatus.FINAL


def test_missing_minutes_are_counted_and_not_filled():
    partial = {at: item for at, item in MINUTES.items() if at != OPEN + MINUTE}
    built = build_bar(SLOT, partial)
    assert (built.high, built.volume, built.minutes, built.expected_minutes) == (104, 40, 2, 3)
    assert not built.complete
    assert build_bar(SLOT, {}) is None


def test_a_corrected_minute_marks_the_larger_candle():
    changed = MINUTES | {OPEN: bar("100", "102", "99", "101", 10, CandleStatus.CORRECTED)}
    assert build_bar(SLOT, changed).status is CandleStatus.CORRECTED


# --- Draft NSE calendar ---


def test_nse_calendar_matches_the_circulars():
    calendar = nse_calendar()
    weekdays = [day for day in calendar.holidays if day.weekday() < 5]
    assert len(weekdays) == len(calendar.holidays)  # the circulars list weekend dates separately
    assert sum(day.year == 2026 for day in weekdays) == 16
    assert sum(day.year == 2027 for day in weekdays) == 10
    assert clocks("1h", "2026-02-01", calendar)[-1] == "15:15-15:30"  # Budget Sunday
    assert clocks("1h", "2026-01-15", calendar) == []
    assert clocks("1h", "2026-11-08", calendar) == ["14:20-15:20", "15:20-15:30"]
    auction = calendar.for_instrument(AUCTION)
    assert clocks("1h", "2026-11-08", auction) == ["14:20-15:15"]


def test_closing_auction_exceptions_need_a_special_day():
    with pytest.raises(ValidationError):
        SessionCalendar.model_validate(
            CALENDAR.model_dump(mode="json")
            | {"closing_auction_special": {"2026-12-29": [{"open": "10:00", "close": "11:00"}]}}
        )


def test_the_unchecked_nse_calendar_is_not_in_use():
    assert all("DRAFT" not in source.calendar().name for source in SOURCES.values())

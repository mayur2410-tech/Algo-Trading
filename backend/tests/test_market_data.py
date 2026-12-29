import json
import random
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.market_data.models import Candle, InvalidCandle, parse_candle
from app.market_data.quality import IssueCode, check_series
from app.market_data.sessions import CalendarOutOfRange, SessionCalendar, synthetic_calendar

IST = timezone(timedelta(hours=5, minutes=30))
# The example in docs/ARCHITECTURE.md section 6.
EXAMPLE = {
    "instrument_id": "demo-nse-equity-001",
    "exchange": "NSE",
    "timeframe": "1m",
    "open_time": "2026-12-29T03:45:00Z",
    "close_time": "2026-12-29T03:46:00Z",
    "open": "100.00",
    "high": "102.00",
    "low": "99.00",
    "close": "101.00",
    "volume": 15000,
    "source": "synthetic",
    "status": "final",
    "revision": 1,
}


def ist(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=IST)


def candle(clock: str = "09:15", **changes) -> Candle:
    opened = ist("2026-12-29", clock)
    times = {"open_time": opened, "close_time": opened + timedelta(minutes=1)}
    return parse_candle(EXAMPLE | times | changes)


# --- Candle format ---


def test_documented_example_round_trips_exactly():
    parsed = parse_candle(EXAMPLE)
    assert parsed.open == Decimal("100.00")
    assert json.loads(parsed.model_dump_json()) == EXAMPLE


def test_times_are_normalized_to_utc():
    assert candle("09:15").open_time == datetime(2026, 12, 29, 3, 45, tzinfo=UTC)
    assert candle("09:15").open_time.tzinfo is UTC


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"high": "100.50"}, "impossible_range"),
        ({"low": "100.50"}, "impossible_range"),
        ({"high": "98.00", "low": "103.00"}, "impossible_range"),
        ({"low": "0"}, "greater_than"),
        ({"open": "-1"}, "greater_than"),
        ({"open": "NaN"}, "finite_number"),
        ({"open": 100.1}, "inexact_price"),
        ({"volume": -1}, "greater_than_equal"),
        ({"volume": 1.5}, "int_type"),
        ({"open_time": "2026-12-29T03:45:00"}, "timezone_aware"),
        (
            {"open_time": "2026-12-29T03:45:30Z", "close_time": "2026-12-29T03:46:30Z"},
            "off_boundary",
        ),
        ({"close_time": "2026-12-29T03:50:00Z"}, "wrong_duration"),
        ({"revision": 2}, "revision_mismatch"),
        ({"status": "corrected"}, "revision_mismatch"),
        ({"timeframe": "2m"}, "enum"),
        ({"timeframe": "5m"}, "wrong_duration"),
        ({"surprise": 1}, "extra_forbidden"),
    ],
)
def test_invalid_candles_are_rejected_with_a_reason(changes, code):
    with pytest.raises(InvalidCandle) as caught:
        parse_candle(EXAMPLE | changes)
    assert code in caught.value.codes


def test_candles_cannot_be_modified():
    with pytest.raises(ValidationError):
        candle().close = Decimal(1)


# --- Sessions ---

CALENDAR = synthetic_calendar()


def test_normal_day_has_375_minutes():
    minutes = list(CALENDAR.minutes_on(date(2026, 12, 29)))
    assert len(minutes) == 375
    assert minutes[0] == ist("2026-12-29", "09:15")
    assert minutes[-1] == ist("2026-12-29", "15:29")


@pytest.mark.parametrize(
    ("day", "clock", "is_open"),
    [
        ("2026-12-29", "09:14:59", False),
        ("2026-12-29", "09:15", True),
        ("2026-12-29", "15:29:59", True),
        ("2026-12-29", "15:30", False),
        ("2026-12-27", "11:00", False),  # Sunday
        ("2026-06-10", "11:00", False),  # holiday
        ("2026-06-14", "18:30", True),  # special session on a Sunday
        ("2026-06-14", "11:00", False),
        ("2026-11-21", "09:30", True),  # special day with two sessions
        ("2026-11-21", "10:30", False),
        ("2026-11-21", "12:00", True),
    ],
)
def test_open_and_closed_times(day, clock, is_open):
    assert CALENDAR.is_open(ist(day, clock)) is is_open


def test_trading_day_follows_india_not_utc():
    # 20:00 UTC on Monday is already Tuesday in India.
    assert CALENDAR.local_date(datetime(2026, 12, 28, 20, tzinfo=UTC)) == date(2026, 12, 29)


def test_unknown_years_are_refused_rather_than_guessed():
    with pytest.raises(CalendarOutOfRange):
        CALENDAR.is_open(datetime(2028, 1, 3, 5, tzinfo=UTC))
    # Midnight closing the last covered day needs nothing from the day after.
    minutes = CALENDAR.minutes_between(ist("2027-12-31", "00:00"), ist("2028-01-01", "00:00"))
    assert len(list(minutes)) == 375


def test_times_without_a_zone_are_refused():
    with pytest.raises(ValueError, match="time zone"):
        CALENDAR.is_open(datetime(2026, 12, 29, 10))


@pytest.mark.parametrize(
    "change",
    [
        {"regular": {"open": "15:30", "close": "09:15"}},
        {"holidays": ["2031-01-01"]},
        {"timezone": "Not/AZone"},
        {
            "special": {
                "2026-06-14": [
                    {"open": "10:00", "close": "12:00"},
                    {"open": "11:00", "close": "13:00"},
                ]
            }
        },
    ],
)
def test_broken_calendars_are_refused(change):
    with pytest.raises((ValidationError, LookupError)):
        SessionCalendar.model_validate(CALENDAR.model_dump(mode="json") | change)


# --- Series quality ---

START, END = ist("2026-12-29", "09:15"), ist("2026-12-29", "09:18")


def check(*candles: Candle):
    series = check_series(candles, CALENDAR, START, END)
    issues = [(i.code.value, i.open_time.astimezone(IST).strftime("%H:%M")) for i in series.issues]
    return series, issues


A, B, C = candle("09:15"), candle("09:16"), candle("09:17")


def test_clean_series():
    series, issues = check(A, B, C)
    assert series.candles == (A, B, C) and series.complete and issues == []


def test_gap_is_reported_and_not_filled():
    series, issues = check(A, C)
    assert series.candles == (A, C) and not series.complete
    assert issues == [("missing", "09:16")]


def test_empty_series_reports_every_minute():
    series, issues = check()
    assert series.candles == () and len(issues) == 3


def test_duplicate_and_order_are_reported_without_losing_data():
    series, issues = check(B, A, A, C)
    assert series.candles == (A, B, C) and series.complete
    assert issues == [("duplicate", "09:15"), ("out_of_order", "09:15"), ("out_of_order", "09:15")]


def test_newest_revision_wins_in_any_order():
    fixed = candle("09:16", status="corrected", revision=2, close="101.50")
    for order in ((A, B, fixed, C), (A, fixed, B, C)):
        series, _ = check(*order)
        assert series.candles == (A, fixed, C) and series.complete


def test_conflicting_versions_are_not_trusted_until_corrected():
    other = candle("09:16", close="100.50")
    series, issues = check(A, B, other, C)
    assert series.candles == (A, C) and not series.complete
    assert issues == [("conflict", "09:16")]

    fixed = candle("09:16", status="corrected", revision=2)
    for order in ((B, other, fixed), (fixed, B, other)):
        assert check(A, *order, C)[0].candles == (A, fixed, C)


def test_unusable_candles_are_left_out():
    provisional = candle("09:16", status="provisional")
    _, issues = check(A, provisional, C)
    assert issues == [("missing", "09:16"), ("not_final", "09:16")]
    series, issues = check(candle("09:10"), A, B, C, candle("09:20"))
    assert series.complete
    assert issues == [("outside_range", "09:10"), ("outside_range", "09:20")]

    evening = check_series([candle("16:00")], CALENDAR, START, ist("2026-12-29", "17:00"))
    assert evening.candles == ()
    assert IssueCode.OUTSIDE_SESSION in {i.code for i in evening.issues}


def test_result_does_not_depend_on_arrival_order():
    fixed = candle("09:16", status="corrected", revision=2)
    items = [A, B, candle("09:16", close="100.50"), fixed, C, candle("09:17", close="100.50")]
    expected = check(*items)[0].candles
    shuffler = random.Random(7)  # noqa: S311
    for _ in range(50):
        shuffler.shuffle(items)
        assert check(*items)[0].candles == expected == (A, fixed)


def test_mixed_series_is_a_programming_error():
    with pytest.raises(ValueError, match="one instrument"):
        check(A, candle("09:16", instrument_id="other"))

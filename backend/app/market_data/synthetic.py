"""Offline provider of invented data. Same seed, same candles, on any machine."""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from random import Random

from app.market_data.clock import Clock
from app.market_data.models import (
    Candle,
    CandleStatus,
    Exchange,
    Instrument,
    Snapshot,
    Timeframe,
)
from app.market_data.provider import (
    AuthenticationExpired,
    ConnectionState,
    InvalidRequest,
    MarketUpdate,
    NotConnected,
    ProviderHealth,
    ProviderUnavailable,
    RateLimited,
    StreamDisconnected,
    UnknownInstrument,
)
from app.market_data.sessions import SessionCalendar

SOURCE = "synthetic"
TICK = Decimal("0.05")
RETRY_AFTER = timedelta(seconds=1)
_NAMES = (
    "ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL", "INDIA", "JULIET",
)  # fmt: skip

INSTRUMENTS = tuple(
    Instrument(
        id=f"synthetic-{name.lower()}",
        symbol=f"SYN-{name}",
        name=f"Synthetic {name.title()} (not a real company)",
        exchange=Exchange.NSE,
        tick_size=TICK,
        source=SOURCE,
        closing_auction=index % 2 == 0,
    )
    for index, name in enumerate(_NAMES)
)
# Opening price level in ticks: 100.00, 250.00, 400.00 and so on.
_BASE_TICKS = {item.id: 2_000 + 3_000 * index for index, item in enumerate(INSTRUMENTS)}


@dataclass(frozen=True, slots=True)
class Faults:
    """Problems to inject. The sets hold the open times of the affected minutes."""

    missing: frozenset[datetime] = frozenset()
    duplicated: frozenset[datetime] = frozenset()
    corrected: frozenset[datetime] = frozenset()  # history adds a second, changed revision
    late: frozenset[datetime] = frozenset()  # live candle arrives one minute after closing
    unavailable: bool = False
    rate_limited_requests: int = 0  # this many requests are refused first
    expire_after_requests: int | None = None  # session ends after this many, once
    disconnect_after_updates: int | None = None  # live stream drops after this many, once

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(value, frozenset) and any(at.tzinfo is None for at in value):
                raise ValueError(f"{field.name} times must include a time zone")


@dataclass(frozen=True, slots=True)
class _Bar:
    open_time: datetime
    open: int
    high: int
    low: int
    close: int
    volume: int
    volume_before: int  # traded earlier the same day
    high_first: bool


def _build_day(seed: int, instrument_id: str, day: date, calendar: SessionCalendar) -> list[_Bar]:
    # Seeding per instrument and day makes a candle independent of the range requested.
    # Only random() is used: Python guarantees its sequence across versions.
    rng = Random(f"{seed}:{instrument_id}:{day.isoformat()}")  # noqa: S311

    def pick(low: int, high: int) -> int:
        return low + int(rng.random() * (high - low + 1))

    base = _BASE_TICKS[instrument_id]
    price = base + pick(-base // 50, base // 50)
    floor, traded, bars = base // 2, 0, []
    for minute in calendar.minutes_on(day):
        opened = max(floor, price + pick(-2, 2))
        closed = max(floor, opened + pick(-6, 6))
        volume = pick(100, 5_000)
        bars.append(
            _Bar(
                open_time=minute,
                open=opened,
                high=max(opened, closed) + pick(0, 4),
                low=min(opened, closed) - pick(0, 4),
                close=closed,
                volume=volume,
                volume_before=traded,
                high_first=rng.random() < 0.5,
            )
        )
        price, traded = closed, traded + volume
    return bars


class SyntheticProvider:
    source = SOURCE

    def __init__(
        self,
        calendar: SessionCalendar,
        clock: Clock,
        *,
        seed: int = 1,
        faults: Faults | None = None,
    ) -> None:
        self._calendar = calendar
        calendars = {item.id: calendar.for_instrument(item) for item in INSTRUMENTS}
        self._clock = clock
        self._faults = faults or Faults()
        self._state = ConnectionState.DISCONNECTED
        self._last_message_at: datetime | None = None
        self._rate_limited_left = self._faults.rate_limited_requests
        self._requests = 0
        self._has_expired = False
        self._updates = 0
        self._has_disconnected = False
        self._day = lru_cache(maxsize=256)(
            lambda instrument_id, day: _build_day(
                seed, instrument_id, day, calendars[instrument_id]
            )
        )

    async def connect(self) -> None:
        if self._faults.unavailable:
            self._state = ConnectionState.UNAVAILABLE
            raise ProviderUnavailable("synthetic outage")
        self._state = ConnectionState.CONNECTED

    async def close(self) -> None:
        self._state = ConnectionState.DISCONNECTED

    def health(self) -> ProviderHealth:
        return ProviderHealth(self._state, self._last_message_at)

    async def list_instruments(self) -> Sequence[Instrument]:
        self._begin_request()
        return INSTRUMENTS

    async def fetch_candles(
        self, instrument_id: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> Sequence[Candle]:
        self._begin_request()
        self._require_known([instrument_id])
        if start.tzinfo is None or end.tzinfo is None or start >= end:
            raise InvalidRequest("start must be before end, and both need a time zone")
        if timeframe is not Timeframe.M1:
            raise InvalidRequest("only 1m candles are available")

        found: list[Candle] = []
        now, faults = self._clock.now(), self._faults
        day, last = self._calendar.local_date(start), self._calendar.local_date(end)
        while day <= last:
            if self._calendar.valid_from <= day <= self._calendar.valid_to:
                for bar in self._day(instrument_id, day):
                    at = bar.open_time
                    if not start <= at < end or at + timeframe.duration > now:
                        continue
                    if at in faults.missing:
                        continue
                    candle = self._candle(instrument_id, bar, CandleStatus.FINAL)
                    found.append(candle)
                    if at in faults.duplicated:
                        found.append(candle)
                    if at in faults.corrected:
                        found.append(self._candle(instrument_id, bar, CandleStatus.CORRECTED))
            day += timedelta(days=1)
        return found

    async def subscribe(self, instrument_ids: Sequence[str]) -> AsyncIterator[MarketUpdate]:
        self._begin_request()
        self._require_known(instrument_ids)
        async for update in self._live(list(dict.fromkeys(instrument_ids))):
            self._require_connected()
            limit = self._faults.disconnect_after_updates
            if limit is not None and not self._has_disconnected and self._updates >= limit:
                self._has_disconnected = True
                self._state = ConnectionState.DISCONNECTED
                raise StreamDisconnected("synthetic disconnect")
            self._updates += 1
            self._last_message_at = self._clock.now()
            yield update

    async def _live(self, instrument_ids: list[str]) -> AsyncIterator[MarketUpdate]:
        """From the next whole minute until the calendar ends."""
        started, faults = self._clock.now(), self._faults
        day = self._calendar.local_date(started)
        delayed: list[Candle] = []
        while day <= self._calendar.valid_to:
            # Instruments can close at different times, so not all have a bar every minute.
            minutes: dict[datetime, list[tuple[str, _Bar]]] = {}
            for item in instrument_ids:
                for bar in self._day(item, day):
                    minutes.setdefault(bar.open_time, []).append((item, bar))
            for minute, bars in sorted(minutes.items()):
                if minute < started:
                    continue
                for step in range(3):
                    await self._clock.sleep_until(minute + timedelta(seconds=20 * step))
                    for item, bar in bars:
                        yield self._snapshot(item, bar, step)
                await self._clock.sleep_until(minute + Timeframe.M1.duration)
                arriving, delayed = delayed, []
                for item, bar in bars:
                    candle = self._candle(item, bar, CandleStatus.PROVISIONAL)
                    if minute in faults.missing:
                        continue
                    if minute in faults.late:
                        delayed.append(candle)
                        continue
                    yield candle
                    if minute in faults.duplicated:
                        yield candle
                for candle in arriving:
                    yield candle
            if delayed:  # The session ended before the next minute could carry them.
                await self._clock.sleep_until(delayed[-1].close_time + Timeframe.M1.duration)
                for candle in delayed:
                    yield candle
                delayed = []
            day += timedelta(days=1)

    def _candle(self, instrument_id: str, bar: _Bar, status: CandleStatus) -> Candle:
        corrected = status is CandleStatus.CORRECTED
        return Candle(
            instrument_id=instrument_id,
            exchange=Exchange.NSE,
            timeframe=Timeframe.M1,
            open_time=bar.open_time,
            close_time=bar.open_time + Timeframe.M1.duration,
            open=bar.open * TICK,
            high=(bar.high + corrected) * TICK,
            low=bar.low * TICK,
            close=bar.close * TICK,
            volume=bar.volume + corrected,
            source=SOURCE,
            status=status,
            revision=2 if corrected else 1,
        )

    def _snapshot(self, instrument_id: str, bar: _Bar, step: int) -> Snapshot:
        extremes = (bar.high, bar.low) if bar.high_first else (bar.low, bar.high)
        return Snapshot(
            instrument_id=instrument_id,
            exchange=Exchange.NSE,
            event_time=bar.open_time + timedelta(seconds=20 * step),
            last_price=(bar.open, *extremes)[step] * TICK,
            day_volume=bar.volume_before + bar.volume * step // 3,
            source=SOURCE,
        )

    def _begin_request(self) -> None:
        self._require_connected()
        if self._rate_limited_left > 0:
            self._rate_limited_left -= 1
            raise RateLimited(RETRY_AFTER)
        limit = self._faults.expire_after_requests
        if limit is not None and not self._has_expired and self._requests >= limit:
            self._has_expired = True
            self._state = ConnectionState.EXPIRED
            raise AuthenticationExpired("synthetic session expired")
        self._requests += 1

    def _require_connected(self) -> None:
        if self._state is ConnectionState.EXPIRED:
            raise AuthenticationExpired("synthetic session expired")
        if self._state is ConnectionState.UNAVAILABLE:
            raise ProviderUnavailable("synthetic outage")
        if self._state is not ConnectionState.CONNECTED:
            raise NotConnected("call connect() first")

    @staticmethod
    def _require_known(instrument_ids: Sequence[str]) -> None:
        unknown = [item for item in instrument_ids if item not in _BASE_TICKS]
        if unknown or not instrument_ids:
            raise UnknownInstrument(", ".join(unknown) or "no instruments given")

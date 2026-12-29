"""Behaviour every provider must have. Subclass it and supply the `case` fixture."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.market_data.models import Candle, CandleStatus, Snapshot, Timeframe
from app.market_data.provider import (
    ConnectionState,
    InvalidRequest,
    MarketDataProvider,
    NotConnected,
    UnknownInstrument,
    load_history,
)
from app.market_data.sessions import SessionCalendar

M1 = Timeframe.M1
CONTRACT = {
    "source", "connect", "close", "list_instruments", "fetch_candles", "subscribe", "health",
}  # fmt: skip


@dataclass
class ProviderCase:
    make: Callable[[], MarketDataProvider]  # not yet connected; its clock is inside the session
    calendar: SessionCalendar
    now: datetime
    start: datetime  # a complete, already closed session
    end: datetime


class ProviderContract:
    @pytest.fixture
    async def provider(self, case: ProviderCase):
        provider = case.make()
        await provider.connect()
        yield provider
        await provider.close()

    def test_offers_data_only(self, case):
        """Any new public member, an order function above all, must be a deliberate decision."""
        public = {name for name in dir(case.make()) if not name.startswith("_")}
        assert public == CONTRACT
        assert {name for name in vars(MarketDataProvider) if name[0] != "_"} == CONTRACT

    async def test_needs_a_connection(self, case):
        provider = case.make()
        assert provider.health().state is ConnectionState.DISCONNECTED
        with pytest.raises(NotConnected):
            await provider.list_instruments()
        await provider.connect()
        assert provider.health().state is ConnectionState.CONNECTED
        await provider.close()
        with pytest.raises(NotConnected):
            await provider.list_instruments()

    async def test_instruments_are_unique_and_labelled(self, provider):
        instruments = await provider.list_instruments()
        assert instruments
        assert len({i.id for i in instruments}) == len(instruments)
        assert {i.source for i in instruments} == {provider.source}

    async def test_history_is_complete_labelled_and_in_utc(self, provider, case):
        instrument = (await provider.list_instruments())[0]
        series = await load_history(
            provider, case.calendar, instrument.id, M1, case.start, case.end
        )
        assert series.complete and series.issues == ()
        assert len(series.candles) == len(list(case.calendar.minutes_between(case.start, case.end)))
        for candle in series.candles:
            assert candle.source == provider.source
            assert candle.instrument_id == instrument.id
            assert candle.open_time.tzinfo is UTC
            assert candle.status is not CandleStatus.PROVISIONAL

    async def test_history_range_includes_start_and_excludes_end(self, provider, case):
        instrument = (await provider.list_instruments())[0]
        end = case.start + timedelta(minutes=2)
        candles = await provider.fetch_candles(instrument.id, M1, case.start, end)
        assert [c.open_time for c in candles] == [case.start, case.start + timedelta(minutes=1)]

    async def test_history_never_returns_an_unclosed_candle(self, provider, case):
        instrument = (await provider.list_instruments())[0]
        candles = await provider.fetch_candles(
            instrument.id, M1, case.now - timedelta(minutes=5), case.now + timedelta(minutes=5)
        )
        assert candles
        assert max(c.close_time for c in candles) <= case.now

    async def test_bad_requests_are_refused(self, provider, case):
        instrument = (await provider.list_instruments())[0]
        with pytest.raises(UnknownInstrument):
            await provider.fetch_candles("no-such-instrument", M1, case.start, case.end)
        with pytest.raises(UnknownInstrument):
            await anext(provider.subscribe(["no-such-instrument"]))
        for start, end in (
            (case.end, case.start),
            (case.start, case.start),
            (case.start.replace(tzinfo=None), case.end),
        ):
            with pytest.raises(InvalidRequest):
                await provider.fetch_candles(instrument.id, M1, start, end)

    async def test_live_updates_are_provisional_and_labelled(self, provider, case):
        instrument = (await provider.list_instruments())[0]
        assert provider.health().last_message_at is None
        snapshots = 0
        async for update in provider.subscribe([instrument.id]):
            assert update.source == provider.source
            if isinstance(update, Candle):
                assert update.status is CandleStatus.PROVISIONAL
                assert update.open_time >= case.now
                break
            assert isinstance(update, Snapshot)
            snapshots += 1
        assert snapshots
        assert provider.health().last_message_at is not None

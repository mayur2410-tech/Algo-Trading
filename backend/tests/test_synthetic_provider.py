from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

import pytest
from provider_contract import M1, ProviderCase, ProviderContract

from app.market_data.clock import SimulatedClock, SystemClock
from app.market_data.models import Candle, CandleStatus, Snapshot
from app.market_data.provider import (
    AuthenticationExpired,
    ConnectionState,
    ProviderUnavailable,
    RateLimited,
    StreamDisconnected,
    load_history,
)
from app.market_data.quality import IssueCode
from app.market_data.sessions import synthetic_calendar
from app.market_data.synthetic import INSTRUMENTS, Faults, SyntheticProvider

CALENDAR = synthetic_calendar()
NOW = datetime(2026, 12, 29, 5, 0, tzinfo=UTC)  # 10:30 in India
DAY = datetime(2026, 12, 28, 3, 45, tzinfo=UTC)  # previous session opens
DAY_END = DAY + timedelta(minutes=375)
ALPHA = INSTRUMENTS[0].id
MINUTE = timedelta(minutes=1)
# ALPHA at 09:15 on 2026-12-28 with seed 1: open, high, low, close, volume.
GOLDEN = (Decimal("101.40"), Decimal("101.45"), Decimal("101.25"), Decimal("101.35"), 2363)


def make(now: datetime = NOW, seed: int = 1, **faults) -> SyntheticProvider:
    return SyntheticProvider(CALENDAR, SimulatedClock(now), seed=seed, faults=Faults(**faults))


async def connected(**kwargs) -> SyntheticProvider:
    provider = make(**kwargs)
    await provider.connect()
    return provider


async def take(provider: SyntheticProvider, count: int, ids=(ALPHA,)) -> list[Snapshot | Candle]:
    updates = []
    async for update in provider.subscribe(list(ids)):
        updates.append(update)
        if len(updates) == count:
            break
    return updates


class TestSyntheticContract(ProviderContract):
    @pytest.fixture
    def case(self) -> ProviderCase:
        return ProviderCase(make, CALENDAR, NOW, DAY, DAY_END)


async def test_instruments_are_obviously_fake():
    instruments = await (await connected()).list_instruments()
    assert len(instruments) == 10
    for item in instruments:
        assert item.symbol.startswith("SYN-") and "not a real company" in item.name


async def test_known_candle_never_changes():
    """Pins the generator: a change here changes every stored synthetic result."""
    [candle] = await (await connected()).fetch_candles(ALPHA, M1, DAY, DAY + MINUTE)
    values = (candle.open, candle.high, candle.low, candle.close, candle.volume)
    assert values == GOLDEN


async def test_same_seed_same_data_however_it_is_fetched():
    whole = await (await connected()).fetch_candles(ALPHA, M1, DAY, DAY_END)
    other = await connected()
    middle = DAY + timedelta(minutes=97)
    later = await other.fetch_candles(ALPHA, M1, middle, DAY_END)
    earlier = await other.fetch_candles(ALPHA, M1, DAY, middle)
    assert [*earlier, *later] == whole
    assert whole != await (await connected(seed=2)).fetch_candles(ALPHA, M1, DAY, DAY_END)
    beta = await other.fetch_candles(INSTRUMENTS[1].id, M1, DAY, DAY_END)
    assert [c.volume for c in beta] != [c.volume for c in whole]


async def test_every_instrument_is_clean_over_weekends_and_special_days():
    provider = await connected()
    start = datetime(2026, 11, 16, tzinfo=UTC)
    end = start + timedelta(days=7)
    for item in INSTRUMENTS:
        series = await load_history(provider, CALENDAR, item, M1, start, end)
        # Mon, Tue, Thu and Fri; Wednesday is a holiday; Saturday has 45 + 60 minutes.
        # Closing-auction instruments stopped at 15:15 on normal days in this period.
        normal = 360 if item.closing_auction else 375
        assert series.issues == () and len(series.candles) == 4 * normal + 105
        assert all(price % item.tick_size == 0 for c in series.candles for price in (c.high, c.low))


async def test_history_faults_are_reported():
    gap, twice, fixed = DAY, DAY + MINUTE, DAY + 2 * MINUTE
    provider = await connected(
        missing=frozenset({gap}), duplicated=frozenset({twice}), corrected=frozenset({fixed})
    )
    series = await load_history(provider, CALENDAR, INSTRUMENTS[0], M1, DAY, DAY_END)
    assert [(i.code, i.open_time) for i in series.issues] == [
        (IssueCode.MISSING, gap),
        (IssueCode.DUPLICATE, twice),
    ]
    assert len(series.candles) == 374
    assert series.candles[1].status is CandleStatus.CORRECTED and series.candles[1].revision == 2


async def test_live_candles_agree_with_later_history():
    provider = await connected()
    updates = await take(provider, 4 * 5 * 2, ids=(ALPHA, INSTRUMENTS[1].id))
    live = [u for u in updates if isinstance(u, Candle) and u.instrument_id == ALPHA]
    history = await provider.fetch_candles(ALPHA, M1, NOW, NOW + 5 * MINUTE)
    assert len(live) == 5
    ignored = {"status"}
    assert [c.model_dump(exclude=ignored) for c in live] == [
        c.model_dump(exclude=ignored) for c in history
    ]


async def test_snapshots_stay_inside_their_candle_and_volume_only_grows():
    updates = await take(await connected(), 40)
    snapshots = [u for u in updates if isinstance(u, Snapshot)]
    candles = {c.open_time: c for c in updates if isinstance(c, Candle)}
    assert all(a.day_volume <= b.day_volume for a, b in pairwise(snapshots))
    for item in snapshots:
        candle = candles[item.event_time.replace(second=0)]
        assert candle.low <= item.last_price <= candle.high


async def test_live_feed_waits_for_the_next_session():
    after_close = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)  # Friday 17:30 in India
    [first] = await take(await connected(now=after_close), 1)
    assert isinstance(first, Snapshot) and first.event_time == DAY  # Monday 09:15


async def test_live_candle_faults():
    minutes = [NOW + i * MINUTE for i in range(5)]
    provider = await connected(
        missing=frozenset({minutes[0]}),
        duplicated=frozenset({minutes[1]}),
        late=frozenset({minutes[2]}),
    )
    updates = await take(provider, 3 * 5 + 5)
    times = [u.open_time for u in updates if isinstance(u, Candle)]
    assert times == [minutes[1], minutes[1], minutes[3], minutes[2], minutes[4]]


async def test_late_candle_at_the_close_still_arrives():
    last = DAY_END - MINUTE
    provider = await connected(now=last, late=frozenset({last}))
    updates = await take(provider, 4)
    assert isinstance(updates[3], Candle) and updates[3].open_time == last
    assert provider.health().last_message_at == DAY_END + MINUTE


async def test_disconnect_then_reconnect():
    provider = await connected(disconnect_after_updates=2)
    received = []
    with pytest.raises(StreamDisconnected):
        async for update in provider.subscribe([ALPHA]):
            received.append(update)
    assert len(received) == 2
    assert provider.health().state is ConnectionState.DISCONNECTED
    await provider.connect()
    assert len(await take(provider, 5)) == 5


async def test_closing_stops_the_stream():
    provider = await connected()
    stream = provider.subscribe([ALPHA])
    await anext(stream)
    await provider.close()
    with pytest.raises(Exception, match="connect"):
        await anext(stream)


async def test_rate_limit_then_success():
    provider = await connected(rate_limited_requests=2)
    for _ in range(2):
        with pytest.raises(RateLimited) as caught:
            await provider.list_instruments()
        assert caught.value.retryable and caught.value.retry_after > timedelta(0)
    assert await provider.list_instruments()


async def test_expired_session_needs_a_new_connection():
    provider = await connected(expire_after_requests=1)
    await provider.list_instruments()
    for _ in range(2):
        with pytest.raises(AuthenticationExpired) as caught:
            await provider.list_instruments()
        assert not caught.value.retryable
    assert provider.health().state is ConnectionState.EXPIRED
    await provider.connect()
    assert await provider.list_instruments()


async def test_outage():
    provider = make(unavailable=True)
    with pytest.raises(ProviderUnavailable):
        await provider.connect()
    assert provider.health().state is ConnectionState.UNAVAILABLE


def test_fault_times_need_a_zone():
    with pytest.raises(ValueError, match="time zone"):
        Faults(missing=frozenset({datetime(2026, 12, 28, 9, 15)}))


async def test_system_clock_waits():
    clock = SystemClock()
    target = clock.now() + timedelta(milliseconds=30)
    await clock.sleep_until(target)
    assert clock.now() >= target

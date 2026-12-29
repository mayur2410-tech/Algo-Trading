"""What every market data provider must offer. Data only: it has no order functions."""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import ClassVar, Protocol

from app.market_data.models import Candle, Instrument, Snapshot, Timeframe
from app.market_data.quality import CheckedSeries, check_series
from app.market_data.sessions import SessionCalendar


class ProviderError(Exception):
    """`retryable` means the same call may succeed later without any other action."""

    retryable: ClassVar[bool] = False


class NotConnected(ProviderError):
    """Call connect() first."""


class AuthenticationExpired(ProviderError):
    """The provider session ended. Call connect() again."""


class UnknownInstrument(ProviderError):
    pass


class InvalidRequest(ProviderError):
    pass


class RateLimited(ProviderError):
    retryable = True

    def __init__(self, retry_after: timedelta) -> None:
        self.retry_after = retry_after
        super().__init__(f"rate limited; retry after {retry_after.total_seconds():g}s")


class ProviderUnavailable(ProviderError):
    retryable = True


class StreamDisconnected(ProviderError):
    """The live stream dropped. Call connect(), then subscribe() again."""


class ConnectionState(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    EXPIRED = "expired"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    state: ConnectionState
    last_message_at: datetime | None  # last live update delivered


MarketUpdate = Snapshot | Candle


class MarketDataProvider(Protocol):
    @property
    def source(self) -> str:
        """Label carried by every record this provider returns."""
        ...

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    async def list_instruments(self) -> Sequence[Instrument]: ...

    async def fetch_candles(
        self, instrument_id: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> Sequence[Candle]:
        """Candles as the provider sent them, with start <= open time < end.

        Never includes a candle that has not closed. May contain gaps or duplicates, so
        consumers call load_history() instead.
        """
        ...

    def subscribe(self, instrument_ids: Sequence[str]) -> AsyncIterator[MarketUpdate]:
        """Live snapshots and provisional candles. Errors are raised while iterating."""
        ...

    def health(self) -> ProviderHealth: ...


async def load_history(
    provider: MarketDataProvider,
    calendar: SessionCalendar,
    instrument: Instrument,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
) -> CheckedSeries:
    """Fetch history and check it against the instrument's own trading hours.

    Minutes that have not closed yet are reported missing.
    """
    candles = await provider.fetch_candles(instrument.id, timeframe, start, end)
    expected = (instrument.id, timeframe, provider.source)
    if any((c.instrument_id, c.timeframe, c.source) != expected for c in candles):
        raise ValueError("the provider returned candles for something else")
    return check_series(candles, calendar.for_instrument(instrument), start, end)

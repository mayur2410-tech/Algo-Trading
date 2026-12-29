"""Normalized instruments, candles and snapshots, independent of any provider."""

from collections.abc import Mapping
from datetime import UTC, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    ValidationError,
    model_validator,
)
from pydantic_core import PydanticCustomError


class Exchange(StrEnum):
    NSE = "NSE"


class Timeframe(StrEnum):
    """Only 1m is fetched and stored. The others are built from it on request."""

    M1 = "1m"
    M3 = "3m"
    M5 = "5m"
    M10 = "10m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1h"

    @property
    def duration(self) -> timedelta:
        minutes = 60 if self is Timeframe.H1 else int(self.value.removesuffix("m"))
        return timedelta(minutes=minutes)


class CandleStatus(StrEnum):
    PROVISIONAL = "provisional"  # may still change; never an input to a decision
    FINAL = "final"
    CORRECTED = "corrected"  # replaces an earlier final candle for the same minute


def _reject_float(value: object) -> object:
    if isinstance(value, float | bool):
        raise PydanticCustomError("inexact_price", "Prices must be decimals or strings, not floats")
    return value


UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]
Price = Annotated[Decimal, BeforeValidator(_reject_float), Field(gt=0)]
Volume = Annotated[StrictInt, Field(ge=0)]
Identifier = Annotated[str, Field(min_length=1, max_length=80)]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Instrument(_Record):
    id: Identifier
    symbol: Identifier
    name: Identifier
    exchange: Exchange
    tick_size: Price
    lot_size: Annotated[StrictInt, Field(ge=1)] = 1
    closing_auction: bool = False  # may have different closing hours; see SessionCalendar
    source: Identifier


class Candle(_Record):
    """One bar, identified by its open time. The close time is exclusive."""

    instrument_id: Identifier
    exchange: Exchange
    timeframe: Timeframe
    open_time: UtcDatetime
    close_time: UtcDatetime
    open: Price
    high: Price
    low: Price
    close: Price
    volume: Volume
    source: Identifier
    status: CandleStatus
    revision: Annotated[StrictInt, Field(ge=1)] = 1

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        # India is UTC+05:30, so whole minutes in UTC are whole minutes on the exchange.
        if self.open_time.second or self.open_time.microsecond:
            raise PydanticCustomError("off_boundary", "Open time must be a whole minute")
        if self.close_time - self.open_time != self.timeframe.duration:
            raise PydanticCustomError("wrong_duration", "Close time does not match the timeframe")
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise PydanticCustomError("impossible_range", "High and low must span open and close")
        if (self.status is CandleStatus.CORRECTED) != (self.revision > 1):
            raise PydanticCustomError(
                "revision_mismatch", "Only corrected candles have a revision above 1"
            )
        return self


class Snapshot(_Record):
    """Latest observed price. Sparse snapshots cannot give a true minute high, low or volume."""

    instrument_id: Identifier
    exchange: Exchange
    event_time: UtcDatetime
    last_price: Price
    day_volume: Volume  # cumulative since the session opened, not per interval
    source: Identifier


class InvalidCandle(ValueError):
    """Provider data that is not a possible candle. `codes` lists every reason found."""

    def __init__(self, error: ValidationError) -> None:
        self.codes = tuple(str(item["type"]) for item in error.errors())
        super().__init__(f"invalid candle: {', '.join(self.codes)}")


def parse_candle(data: Mapping[str, Any]) -> Candle:
    try:
        return Candle.model_validate(data)
    except ValidationError as error:
        raise InvalidCandle(error) from error

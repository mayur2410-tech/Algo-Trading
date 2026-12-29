"""Read-only market data. The same for every tenant, but only for signed-in users."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Self

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict
from sqlalchemy import func, select

from app.api.deps import CurrentPrincipal, DbDep
from app.core.errors import AppError, NotFound
from app.db.models import ImportDay, InstrumentRow
from app.market_data.clock import Clock, SystemClock
from app.market_data.models import CandleStatus, Exchange, Instrument, Timeframe
from app.market_data.reader import CandlePage, GapReason, read_candles
from app.market_data.sessions import CalendarOutOfRange
from app.market_data.sources import SOURCES

router = APIRouter(prefix="/market-data", tags=["market data"])


def get_clock() -> Clock:
    return SystemClock()


class InvalidRange(AppError):
    status_code = 422
    code = "invalid_range"
    message = "The start must be before the end."


class DatesNotCovered(AppError):
    status_code = 422
    code = "dates_not_covered"
    message = "Trading hours are not known for part of this range."


class InstrumentOut(BaseModel):
    id: str
    symbol: str
    name: str
    exchange: Exchange
    tick_size: Decimal
    lot_size: int
    source: str
    imported_from: date | None
    imported_to: date | None


class _FromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CandleOut(_FromAttributes):
    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    status: CandleStatus
    minutes: int
    expected_minutes: int
    complete: bool


class GapOut(_FromAttributes):
    start: datetime
    end: datetime
    minutes: int
    reason: GapReason


class QualityOut(BaseModel):
    """Describes this page only."""

    complete: bool
    gaps: list[GapOut]
    disputed: list[datetime]


class CandlesOut(BaseModel):
    instrument_id: str
    symbol: str
    source: str
    timeframe: Timeframe
    candles: list[CandleOut]
    quality: QualityOut
    next_start: datetime | None

    @classmethod
    def of(cls, row: InstrumentRow, timeframe: Timeframe, page: CandlePage) -> Self:
        return cls(
            instrument_id=row.id,
            symbol=row.symbol,
            source=row.source,
            timeframe=timeframe,
            candles=[CandleOut.model_validate(bar) for bar in page.bars],
            quality=QualityOut(
                complete=page.complete,
                gaps=[GapOut.model_validate(gap) for gap in page.gaps],
                disputed=list(page.disputed),
            ),
            next_start=page.next_start,
        )


@router.get("/instruments")
async def list_instruments(_: CurrentPrincipal, db: DbDep) -> list[InstrumentOut]:
    rows = await db.execute(
        select(InstrumentRow, func.min(ImportDay.day), func.max(ImportDay.day))
        .outerjoin(ImportDay, ImportDay.instrument_id == InstrumentRow.id)
        .where(InstrumentRow.source.in_(SOURCES))
        .group_by(InstrumentRow.id)
        .order_by(InstrumentRow.symbol)
    )
    return [
        InstrumentOut(
            id=row.id,
            symbol=row.symbol,
            name=row.name,
            exchange=Exchange(row.exchange),
            tick_size=row.tick_size,
            lot_size=row.lot_size,
            source=row.source,
            imported_from=first,
            imported_to=last,
        )
        for row, first, last in rows
    ]


@router.get("/instruments/{instrument_id}/candles")
async def list_candles(
    instrument_id: str,
    start: AwareDatetime,
    end: AwareDatetime,
    _: CurrentPrincipal,
    db: DbDep,
    clock: Annotated[Clock, Depends(get_clock)],
    timeframe: Timeframe = Timeframe.M1,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> CandlesOut:
    """Settled candles with start <= open time < end. Follow `next_start` for more."""
    if start >= end:
        raise InvalidRange()
    row = await db.get(InstrumentRow, instrument_id)
    if row is None or row.source not in SOURCES:
        raise NotFound("Instrument not found.")
    instrument = Instrument(
        id=row.id,
        symbol=row.symbol,
        name=row.name,
        exchange=Exchange(row.exchange),
        tick_size=row.tick_size,
        lot_size=row.lot_size,
        source=row.source,
        closing_auction=row.closing_auction,
    )
    calendar = SOURCES[row.source].calendar().for_instrument(instrument)
    try:
        page = await read_candles(
            db,
            calendar,
            row.id,
            timeframe,
            start.astimezone(UTC),
            end.astimezone(UTC),
            limit=limit,
            now=clock.now(),
        )
    except (CalendarOutOfRange, OverflowError) as error:
        raise DatesNotCovered() from error
    return CandlesOut.of(row, timeframe, page)

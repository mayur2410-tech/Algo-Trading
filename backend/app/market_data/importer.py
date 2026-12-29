"""Imports settled 1-minute candles into the database. Safe to stop and repeat."""

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import groupby
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.models import CandleRow, ImportDay, ImportRun, InstrumentRow, ReplacedCandleRow
from app.market_data.clock import Clock
from app.market_data.models import Instrument, Timeframe
from app.market_data.provider import (
    AuthenticationExpired,
    MarketDataProvider,
    ProviderUnavailable,
    RateLimited,
    load_history,
)
from app.market_data.quality import CheckedSeries, IssueCode
from app.market_data.sessions import SessionCalendar

ATTEMPTS = 5
VALUES = ("open", "high", "low", "close", "volume")
REJECTED = {IssueCode.OUTSIDE_SESSION, IssueCode.OUTSIDE_RANGE, IssueCode.NOT_FINAL}


class ImportRefused(Exception):
    """The request cannot be run as given."""


@dataclass(frozen=True, slots=True)
class ImportRequest:
    first_day: date
    last_day: date
    symbols: frozenset[str] = frozenset()  # empty means every instrument
    refresh: bool = False  # ask again even for days already complete
    chunk_days: int = 30  # calendar days per provider request
    # Providers publish a candle some time after it closes, so recent minutes are left for later.
    settle: timedelta = timedelta(minutes=2)

    def __post_init__(self) -> None:
        if self.first_day > self.last_day:
            raise ImportRefused("the first day is after the last day")
        if self.chunk_days < 1 or self.settle < timedelta(0):
            raise ImportRefused("chunk_days must be at least 1 and settle cannot be negative")


@dataclass(slots=True)
class ImportSummary:
    days: int = 0
    skipped_days: int = 0
    inserted: int = 0
    corrected: int = 0
    unchanged: int = 0
    rejected: int = 0
    missing: int = 0
    conflicts: int = 0


@dataclass(slots=True)
class Importer:
    engine: AsyncEngine
    provider: MarketDataProvider
    calendar: SessionCalendar
    clock: Clock
    report: Callable[[str], None] = field(default=lambda _: None)

    async def run(self, request: ImportRequest) -> ImportSummary:
        for day in (request.first_day, request.last_day):
            self.calendar.sessions_on(day)  # refuses dates the calendar does not cover
        source = self.provider.source
        # The lock lives on its own connection and disappears if this process dies.
        async with self.engine.connect() as connection:
            lock = await connection.execution_options(isolation_level="AUTOCOMMIT")
            key = func.hashtextextended(f"market-data-import:{source}", 0)
            if not await lock.scalar(select(func.pg_try_advisory_lock(key))):
                raise ImportRefused(f"another {source} import is running")
            try:
                return await self._run_locked(request)
            finally:
                await lock.execute(select(func.pg_advisory_unlock(key)))

    async def _run_locked(self, request: ImportRequest) -> ImportSummary:
        run = ImportRun(
            source=self.provider.source, first_day=request.first_day, last_day=request.last_day
        )
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            # We hold the lock, so a run still marked as running was cut off.
            await db.execute(
                update(ImportRun)
                .where(ImportRun.source == run.source, ImportRun.status == "running")
                .values(status="failed", error="Interrupted", finished_at=func.now())
            )
            db.add(run)
            await db.commit()
            run_id = run.id  # still readable after a rollback
            try:
                summary = await self._import(db, run, request)
            except Exception as error:
                await db.rollback()
                await self._finish(db, run_id, "failed", type(error).__name__)
                raise
            await self._finish(db, run_id, "succeeded", None)
            return summary

    @staticmethod
    async def _finish(db: AsyncSession, run_id: UUID, status: str, error: str | None) -> None:
        await db.execute(
            update(ImportRun)
            .where(ImportRun.id == run_id)
            .values(status=status, error=error, finished_at=func.now())
        )
        await db.commit()

    async def _import(
        self, db: AsyncSession, run: ImportRun, request: ImportRequest
    ) -> ImportSummary:
        await self._call(self.provider.connect)
        try:
            instruments = await self._call(self.provider.list_instruments)
            await self._save_instruments(db, instruments)
            unknown = request.symbols - {item.symbol for item in instruments}
            if unknown:
                raise ImportRefused(f"unknown symbols: {', '.join(sorted(unknown))}")

            summary = ImportSummary()
            for instrument in instruments:
                if request.symbols and instrument.symbol not in request.symbols:
                    continue
                await self._import_instrument(db, run, request, instrument, summary)
            return summary
        finally:
            await self.provider.close()

    async def _import_instrument(
        self,
        db: AsyncSession,
        run: ImportRun,
        request: ImportRequest,
        instrument: Instrument,
        summary: ImportSummary,
    ) -> None:
        calendar = self.calendar.for_instrument(instrument)
        limit = (self.clock.now() - request.settle).replace(second=0, microsecond=0)
        started = [
            day
            for offset in range((request.last_day - request.first_day).days + 1)
            if (sessions := calendar.sessions_on(day := request.first_day + timedelta(offset)))
            and sessions[0].open < limit
        ]
        done = set() if request.refresh else await self._complete_days(db, calendar, instrument)
        await db.commit()  # no open transaction while waiting for the provider
        wanted = [day for day in started if day not in done]
        summary.skipped_days += len(started) - len(wanted)

        for days in _chunks(wanted, request.chunk_days):
            start = calendar.sessions_on(days[0])[0].open
            end = min(calendar.sessions_on(days[-1])[-1].close, limit)

            async def fetch(start: datetime = start, end: datetime = end) -> CheckedSeries:
                return await load_history(
                    self.provider, calendar, instrument, Timeframe.M1, start, end
                )

            series = await self._call(fetch)
            part = await self._store(db, run, calendar, instrument.id, series, start, end)
            for name in ("days", "inserted", "corrected", "unchanged", "rejected"):
                setattr(run, name, getattr(run, name) + getattr(part, name))
            await db.commit()

            for name in ImportSummary.__slots__:
                setattr(summary, name, getattr(summary, name) + getattr(part, name))
            self.report(
                f"{instrument.symbol} {days[0]} to {days[-1]}: {part.inserted} new, "
                f"{part.corrected} corrected, {part.unchanged} unchanged, "
                f"{part.missing} missing, {part.conflicts} in conflict"
            )

    async def _store(
        self,
        db: AsyncSession,
        run: ImportRun,
        calendar: SessionCalendar,
        instrument_id: str,
        series: CheckedSeries,
        start: datetime,
        end: datetime,
    ) -> ImportSummary:
        stored = {
            row.open_time: row
            for row in await db.scalars(
                select(CandleRow).where(
                    CandleRow.instrument_id == instrument_id,
                    CandleRow.open_time >= start,
                    CandleRow.open_time < end,
                )
            )
        }
        part = ImportSummary(rejected=sum(i.code in REJECTED for i in series.issues))
        conflicts = {i.open_time for i in series.issues if i.code is IssueCode.CONFLICT}
        new, replaced = [], []
        for candle in series.candles:
            values = {name: getattr(candle, name) for name in VALUES}
            version = {"status": candle.status.value, "revision": candle.revision}
            current = stored.get(candle.open_time)
            if current is None:
                key = {"instrument_id": instrument_id, "open_time": candle.open_time}
                new.append(key | values | version)
            elif candle.revision > current.revision:
                replaced.append(
                    {
                        name: getattr(current, name)
                        for name in ("instrument_id", "open_time", "revision", "status", *VALUES)
                    }
                    | {"stored_at": current.stored_at}
                )
                for name, value in (values | version).items():
                    setattr(current, name, value)
                current.stored_at = self.clock.now()
            elif candle.revision == current.revision and any(
                getattr(current, name) != value for name, value in values.items()
            ):
                conflicts.add(candle.open_time)  # nothing says which is right: keep ours
            else:
                part.unchanged += 1  # identical, or older than what we hold
        if replaced:
            await db.execute(insert(ReplacedCandleRow), replaced)
        if new:
            await db.execute(insert(CandleRow), new)
        part.inserted, part.corrected = len(new), len(replaced)

        present = stored.keys() | {row["open_time"] for row in new}
        minutes = groupby(calendar.minutes_between(start, end), key=calendar.local_date)
        rows = []
        for day, group in minutes:
            expected = list(group)
            disputed = sorted(conflicts.intersection(expected))
            missing = len(set(expected) - present)
            part.days, part.missing = part.days + 1, part.missing + missing
            part.conflicts += len(disputed)
            rows.append(
                {
                    "instrument_id": instrument_id,
                    "day": day,
                    "run_id": run.id,
                    "covered_until": min(calendar.sessions_on(day)[-1].close, end),
                    "missing": missing,
                    "conflicts": disputed,
                    "calendar_version": calendar.version,
                    "checked_at": self.clock.now(),
                }
            )
        if rows:
            statement = insert(ImportDay).values(rows)
            changes = {
                name: statement.excluded[name]
                for name in rows[0]
                if name not in ("instrument_id", "day")
            }
            await db.execute(
                statement.on_conflict_do_update(
                    index_elements=["instrument_id", "day"], set_=changes
                )
            )
        return part

    @staticmethod
    async def _complete_days(
        db: AsyncSession, calendar: SessionCalendar, instrument: Instrument
    ) -> set[date]:
        rows = await db.execute(
            select(ImportDay.day, ImportDay.covered_until).where(
                ImportDay.instrument_id == instrument.id,
                ImportDay.missing == 0,
                func.cardinality(ImportDay.conflicts) == 0,
                ImportDay.calendar_version == calendar.version,
            )
        )
        return {
            day
            for day, covered in rows
            if (sessions := calendar.sessions_on(day)) and covered >= sessions[-1].close
        }

    async def _save_instruments(self, db: AsyncSession, instruments: Sequence[Instrument]) -> None:
        if any(item.source != self.provider.source for item in instruments):
            raise ValueError("the provider returned instruments labelled with another source")
        for item in instruments:
            values = item.model_dump(mode="python") | {"exchange": item.exchange.value}
            statement = insert(InstrumentRow).values(values)
            saved = await db.scalar(
                statement.on_conflict_do_update(
                    index_elements=["id"],
                    set_={k: v for k, v in values.items() if k not in ("id", "source")}
                    | {"updated_at": func.now()},
                    where=InstrumentRow.source == item.source,
                ).returning(InstrumentRow.id)
            )
            if saved is None:
                raise ValueError(f"{item.id} already belongs to another source")
        await db.commit()

    async def _call[T](self, request: Callable[[], Awaitable[T]]) -> T:
        """Retry what may succeed later, a limited number of times."""
        reconnect = False
        for attempt in range(1, ATTEMPTS + 1):
            wait = timedelta(seconds=2 ** (attempt - 1))
            try:
                if reconnect:
                    await self.provider.connect()
                    reconnect = False
                return await request()
            except AuthenticationExpired:
                if attempt == ATTEMPTS:
                    raise
                reconnect = True
                continue
            except RateLimited as error:
                if attempt == ATTEMPTS:
                    raise
                wait = max(wait, error.retry_after)
            except ProviderUnavailable:
                if attempt == ATTEMPTS:
                    raise
            self.report(f"provider busy or unavailable; retrying in {wait.total_seconds():g}s")
            await self.clock.sleep_until(self.clock.now() + wait)
        raise AssertionError("unreachable")


def _chunks(days: Collection[date], size: int) -> list[list[date]]:
    """Group days so that no group spans more than `size` calendar days."""
    chunks: list[list[date]] = []
    for day in days:
        if chunks and (day - chunks[-1][0]).days < size:
            chunks[-1].append(day)
        else:
            chunks.append([day])
    return chunks

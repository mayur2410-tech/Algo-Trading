"""Turns Angel One's instrument file into our list of NSE shares.

Our instrument ID never changes. Angel One's token is only a property of it, because tokens
and symbols can both change. When it is unclear whether two entries are the same company,
nothing is changed until the owner decides.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.models import InstrumentRow, InstrumentSync
from app.market_data.angel_one.client import parse_json
from app.market_data.angel_one.session import SOURCE
from app.market_data.models import Exchange, Instrument

SEGMENTS = {"NSE", "nse_cm"}  # the documentation shows both spellings
SERIES = "-EQ"
MIN_LISTINGS = 500
MAX_SHRINK = Decimal("0.10")  # a file that lost more shares than this is not trusted
MAX_FOLLOWED = 30


class UnusableFile(ValueError):
    """The file was not applied. The previous list is unchanged."""


class DecisionNeeded(ValueError):
    def __init__(self, questions: Sequence["Question"]) -> None:
        self.questions = questions
        super().__init__(f"{len(questions)} entries need a decision; nothing was changed")


@dataclass(frozen=True, slots=True)
class Listing:
    token: str
    symbol: str
    name: str
    tick_size: Decimal
    lot_size: int
    closing_auction: bool


@dataclass(frozen=True, slots=True)
class Known:
    id: str
    token: str
    symbol: str
    active: bool


@dataclass(frozen=True, slots=True)
class Question:
    token: str
    text: str


@dataclass(slots=True)
class Plan:
    keep: list[tuple[Known, Listing]] = field(default_factory=list)
    new: list[Listing] = field(default_factory=list)
    replaced: list[Known] = field(default_factory=list)  # another company took its place
    gone: list[Known] = field(default_factory=list)  # no longer in the file
    questions: list[Question] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SyncResult:
    total: int
    added: int
    changed: int
    gone: tuple[str, ...]
    followed_gone: tuple[str, ...]


TEST_SYMBOL = f"NSETEST{SERIES}"  # the real file contains exchange test shares


def parse_file(content: bytes, *, min_listings: int = MIN_LISTINGS) -> list[Listing]:
    entries = parse_json(content)
    if not isinstance(entries, list):
        raise UnusableFile("the file is not a list")
    listings = [
        _listing(entry)
        for entry in entries
        if isinstance(entry, dict)
        and entry.get("exch_seg") in SEGMENTS
        and str(entry.get("symbol")).endswith(SERIES)
        and not str(entry["symbol"]).endswith(TEST_SYMBOL)
    ]
    if len(listings) < min_listings:
        raise UnusableFile(f"only {len(listings)} NSE shares found")
    for name in ("token", "symbol"):
        repeated = [
            value
            for value, count in Counter(getattr(x, name) for x in listings).items()
            if count > 1
        ]
        if repeated:
            raise UnusableFile(f"{name} {repeated[0]} appears more than once")
    return listings


def _listing(entry: dict[str, Any]) -> Listing:
    token, symbol = str(entry.get("token")), str(entry["symbol"]).removesuffix(SERIES)
    auction = str(entry.get("is_cas_enabled")).lower()
    try:
        if not (token.isascii() and token.isdigit()) or auction not in ("true", "false"):
            raise ValueError
        # The sample shows 5.000000 for a 0.05 rupee tick, so the file is read as paise.
        checked = Instrument(
            id="check",
            symbol=symbol,
            name=str(entry.get("name") or symbol),
            exchange=Exchange.NSE,
            tick_size=(Decimal(str(entry.get("tick_size"))) / 100).normalize(),
            lot_size=int(str(entry.get("lotsize"))),
            source=SOURCE,
        )
    except (ValueError, InvalidOperation, ValidationError):
        raise UnusableFile(f"the entry for token {token[:20]!r} is not usable") from None
    return Listing(
        token, symbol, checked.name, checked.tick_size, checked.lot_size, auction == "true"
    )


def plan_sync(
    known: Iterable[Known],
    listings: Iterable[Listing],
    same: Collection[str] = (),
    different: Collection[str] = (),
) -> Plan:
    """`same` and `different` are the owner's answers, by token."""
    if overlap := set(same) & set(different):
        raise ValueError(f"token {min(overlap)} is given as both the same and different")
    by_token = {item.token: item for item in known}
    listed = {item.token: item for item in listings}
    missing = {item.symbol: item for item in by_token.values() if item.token not in listed}
    plan, used, unanswered = Plan(), set(), set(same) | set(different)

    for listing in listed.values():
        found = by_token.get(listing.token)
        if found is not None and found.symbol == listing.symbol:
            plan.keep.append((found, listing))
            used.add(found.id)
            continue
        if found is not None:
            text = f"{found.symbol} is now listed as {listing.symbol}"
        elif (found := missing.get(listing.symbol)) is not None:
            text = f"{listing.symbol} used to have token {found.token}"
        else:
            plan.new.append(listing)
            continue
        used.add(found.id)
        unanswered.discard(listing.token)
        if listing.token in same:
            plan.keep.append((found, listing))
        elif listing.token in different:
            plan.replaced.append(found)
            plan.new.append(listing)
        else:
            plan.questions.append(Question(listing.token, text))

    if unanswered:
        raise ValueError(f"there is no open question about token {min(unanswered)}")
    plan.gone = [item for item in by_token.values() if item.active and item.id not in used]
    return plan


async def sync_instruments(
    engine: AsyncEngine,
    content: bytes,
    *,
    same: Collection[str] = (),
    different: Collection[str] = (),
    min_listings: int = MIN_LISTINGS,
) -> SyncResult:
    listings = parse_file(content, min_listings=min_listings)
    async with AsyncSession(engine) as db, db.begin():
        await db.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended("instrument-sync", 0)))
        )
        rows = {
            row.id: row
            for row in await db.scalars(
                select(InstrumentRow).where(
                    InstrumentRow.source == SOURCE, InstrumentRow.provider_token.is_not(None)
                )
            )
        }
        known = [Known(r.id, r.provider_token or "", r.symbol, r.active) for r in rows.values()]
        followed = {row.id for row in rows.values() if row.followed}
        active = sum(item.active for item in known)
        if len(listings) < active * (1 - MAX_SHRINK):
            raise UnusableFile(f"the file has {len(listings)} shares, we have {active}")
        plan = plan_sync(known, listings, same, different)
        if plan.questions:
            raise DecisionNeeded(plan.questions)

        # First let go of symbols and tokens, so that others can take them over.
        moved = [item.id for item, listing in plan.keep if item.symbol != listing.symbol]
        released = [item.id for item in plan.gone]
        await db.execute(
            update(InstrumentRow)
            .where(InstrumentRow.id.in_(moved + released))
            .values(active=False, updated_at=func.now())
        )
        await db.execute(
            update(InstrumentRow)
            .where(InstrumentRow.id.in_([item.id for item in plan.replaced]))
            .values(active=False, followed=False, provider_token=None, updated_at=func.now())
        )
        changed = 0
        for item, listing in plan.keep:
            values = _values(listing)
            row = rows[item.id]
            if any(getattr(row, name) != value for name, value in values.items()):
                changed += 1
                await db.execute(
                    update(InstrumentRow)
                    .where(InstrumentRow.id == item.id)
                    .values(**values, updated_at=func.now())
                )
        if plan.new:
            await db.execute(
                insert(InstrumentRow),
                [
                    {
                        "id": f"nse-{uuid4().hex}",
                        "source": SOURCE,
                        "exchange": Exchange.NSE.value,
                        **_values(listing),
                    }
                    for listing in plan.new
                ],
            )
        db.add(
            InstrumentSync(
                source=SOURCE,
                file_sha256=sha256(content).hexdigest(),
                total=len(listings),
                added=len(plan.new),
                changed=changed,
                gone=len(plan.gone),
            )
        )
        lost = [*plan.gone, *plan.replaced]
        return SyncResult(
            total=len(listings),
            added=len(plan.new),
            changed=changed,
            gone=tuple(sorted(item.symbol for item in plan.gone)),
            followed_gone=tuple(sorted(i.symbol for i in lost if i.id in followed)),
        )


def _values(listing: Listing) -> dict[str, Any]:
    return {
        "symbol": listing.symbol,
        "name": listing.name,
        "tick_size": listing.tick_size,
        "lot_size": listing.lot_size,
        "closing_auction": listing.closing_auction,
        "provider_token": listing.token,
        "active": True,
    }


async def set_followed(engine: AsyncEngine, symbols: Collection[str], followed: bool) -> None:
    wanted = {symbol.upper() for symbol in symbols}
    async with engine.begin() as connection:
        # Shares the sync lock, so two commands cannot pass the limit together.
        await connection.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended("instrument-sync", 0)))
        )
        query = update(InstrumentRow).where(
            InstrumentRow.source == SOURCE, InstrumentRow.symbol.in_(wanted)
        )
        if followed:
            query = query.where(InstrumentRow.active)
        found = await connection.scalars(
            query.values(followed=followed).returning(InstrumentRow.symbol)
        )
        if unknown := wanted - set(found):
            raise ValueError(f"unknown symbols: {', '.join(sorted(unknown))}; nothing was changed")
        count = await connection.scalar(
            select(func.count())
            .select_from(InstrumentRow)
            .where(InstrumentRow.source == SOURCE, InstrumentRow.followed)
        )
        if followed and (count or 0) > MAX_FOLLOWED:
            raise ValueError(f"at most {MAX_FOLLOWED} shares can be followed; nothing was changed")


async def list_followed(engine: AsyncEngine) -> list[tuple[str, str, bool]]:
    """Symbol, name and whether it is still listed."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            select(InstrumentRow.symbol, InstrumentRow.name, InstrumentRow.active)
            .where(InstrumentRow.source == SOURCE, InstrumentRow.followed)
            .order_by(InstrumentRow.symbol)
        )
        return [(symbol, name, active) for symbol, name, active in rows]

"""Operator commands. There is deliberately no web route that starts an import."""

import argparse
import asyncio
from collections.abc import Sequence
from datetime import date

from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import ImportRun
from app.db.session import create_engine
from app.market_data.clock import SystemClock
from app.market_data.importer import Importer, ImportRefused, ImportRequest
from app.market_data.provider import ProviderError
from app.market_data.sessions import CalendarOutOfRange
from app.market_data.sources import SOURCES


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.market_data.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("import", help="import 1-minute candles")
    load.add_argument("--source", choices=sorted(SOURCES), required=True)
    load.add_argument("--from", dest="first", type=date.fromisoformat, required=True)
    load.add_argument("--to", dest="last", type=date.fromisoformat, required=True)
    load.add_argument("--symbols", default="", help="comma-separated; default is all")
    load.add_argument("--refresh", action="store_true", help="ask again for complete days")
    commands.add_parser("runs", help="show the last 10 imports")
    return parser


async def run_import(args: argparse.Namespace) -> None:
    source, clock = SOURCES[args.source], SystemClock()
    calendar = source.calendar()
    symbols = frozenset(filter(None, (item.strip() for item in args.symbols.split(","))))
    request = ImportRequest(args.first, args.last, symbols, refresh=args.refresh)
    engine = create_engine(get_settings())
    try:
        summary = await Importer(
            engine, source.provider(calendar, clock), calendar, clock, report=print
        ).run(request)
    finally:
        await engine.dispose()
    print(
        f"Done: {summary.days} days imported, {summary.skipped_days} already complete, "
        f"{summary.inserted} new, {summary.corrected} corrected, {summary.unchanged} unchanged, "
        f"{summary.missing} missing, {summary.conflicts} in conflict, "
        f"{summary.rejected} rejected"
    )


async def show_runs() -> None:
    engine = create_engine(get_settings())
    try:
        async with engine.connect() as connection:
            query = select(ImportRun.__table__).order_by(ImportRun.started_at.desc()).limit(10)
            for run in await connection.execute(query):
                print(
                    f"{run.started_at:%Y-%m-%d %H:%M} UTC  {run.source}  {run.first_day} to "
                    f"{run.last_day}  {run.status}{f' ({run.error})' if run.error else ''}  "
                    f"{run.days} days, {run.inserted} new, {run.corrected} corrected"
                )
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        asyncio.run(run_import(args) if args.command == "import" else show_runs())
    except (ImportRefused, CalendarOutOfRange, ProviderError) as error:
        raise SystemExit(f"Import stopped: {error or type(error).__name__}") from error


if __name__ == "__main__":
    main()

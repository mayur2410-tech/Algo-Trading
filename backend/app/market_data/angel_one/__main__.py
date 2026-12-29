"""Operator commands for Angel One. See docs/integrations/ANGEL_ONE.md."""

import argparse
import asyncio
from collections.abc import Callable, Sequence
from getpass import getpass

import httpx
from cryptography.fernet import Fernet
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import get_settings
from app.db.session import create_engine
from app.market_data.angel_one.client import AngelOneClient
from app.market_data.angel_one.instruments import (
    DecisionNeeded,
    list_followed,
    set_followed,
    sync_instruments,
)
from app.market_data.angel_one.session import INDIA, AngelOneSession, TokenStore
from app.market_data.angel_one.settings import AngelOneSettings
from app.market_data.clock import Clock, SystemClock
from app.market_data.provider import ProviderError


class Stop(Exception):
    """Ends the command with a message."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="angel-one")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new-key", help="make an encryption key for .env")
    commands.add_parser("check", help="log in, update the shares and log out, in one go")
    commands.add_parser("login", help="start today's session")
    commands.add_parser("logout", help="end the session")
    status = commands.add_parser("status", help="show whether there is a session")
    status.add_argument("--check", action="store_true", help="also ask Angel One")
    sync = commands.add_parser("sync", help="update the list of NSE shares")
    sync.add_argument("--same", nargs="+", default=[], metavar="TOKEN")
    sync.add_argument("--different", nargs="+", default=[], metavar="TOKEN")
    for name in ("follow", "unfollow"):
        commands.add_parser(name).add_argument("symbols", nargs="+")
    commands.add_parser("followed", help="show the followed shares")
    return parser


def load_settings() -> AngelOneSettings:
    try:
        return AngelOneSettings()
    except ValidationError as error:
        names = sorted({f"ANGEL_ONE_{str(e['loc'][0]).upper()}" for e in error.errors()})
        raise Stop(f"set these in .env first: {', '.join(names)}") from None


async def run(
    args: argparse.Namespace,
    engine: AsyncEngine,
    clock: Clock,
    transport: httpx.AsyncBaseTransport | None,
    ask: Callable[[str], str],
) -> None:
    match args.command:
        case "follow" | "unfollow":
            await set_followed(engine, args.symbols, args.command == "follow")
        case "followed":
            pass
        case _:
            await run_with_credentials(args, engine, clock, transport, ask)
            return
    shares = await list_followed(engine)
    for symbol, name, active in shares:
        print(f"{symbol}  {name}{'' if active else '  (no longer listed)'}")
    print(f"{len(shares)} followed")


async def log_in(session: AngelOneSession, ask: Callable[[str], str]) -> None:
    print("Nothing appears while you type. Press Enter after each one.")
    ends = await session.login(ask("PIN: "), ask("One-time code: "))
    print(f"Logged in until {ends.astimezone(INDIA):%d %b %H:%M} India time")


async def log_out(session: AngelOneSession) -> None:
    if await session.logout():
        print("Logged out")
    else:
        print("The session was removed here, but Angel One did not confirm. It ends at midnight")


async def update_shares(
    engine: AsyncEngine,
    client: AngelOneClient,
    same: Sequence[str] = (),
    different: Sequence[str] = (),
) -> None:
    content = await client.download_instruments()
    result = await sync_instruments(engine, content, same=same, different=different)
    print(
        f"{result.total} shares: {result.added} added, {result.changed} changed, "
        f"{len(result.gone)} gone"
    )
    if result.followed_gone:
        print(f"No longer listed but followed: {', '.join(result.followed_gone)}")


async def run_with_credentials(
    args: argparse.Namespace,
    engine: AsyncEngine,
    clock: Clock,
    transport: httpx.AsyncBaseTransport | None,
    ask: Callable[[str], str],
) -> None:
    settings = load_settings()
    contacts_angel_one = args.command != "status" or args.check
    if contacts_angel_one and not settings.live_enabled:
        raise Stop("ANGEL_ONE_LIVE_ENABLED is false, so nothing was sent")
    client = AngelOneClient(settings, clock, transport)
    session = AngelOneSession(client, TokenStore(engine, settings), settings, clock)
    try:
        match args.command:
            case "check":
                await log_in(session, ask)
                try:
                    print(f"Angel One confirms. Exchanges: {await session.exchanges()}")
                    await update_shares(engine, client)
                finally:
                    await log_out(session)
            case "login":
                await log_in(session, ask)
            case "logout":
                await log_out(session)
            case "status":
                ends = (await session.tokens()).expires_at
                print(f"Logged in until {ends.astimezone(INDIA):%d %b %H:%M} India time")
                if args.check:
                    print(f"Angel One confirms. Exchanges: {await session.exchanges()}")
            case "sync":
                await update_shares(engine, client, args.same, args.different)
    finally:
        await client.close()


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Clock | None = None,
    ask: Callable[[str], str] = getpass,
) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "new-key":
        print(Fernet.generate_key().decode())
        return

    async def with_engine() -> None:
        engine = create_engine(get_settings())
        try:
            await run(args, engine, clock or SystemClock(), transport, ask)
        finally:
            await engine.dispose()

    try:
        asyncio.run(with_engine())
    except DecisionNeeded as error:
        lines = [f"  {item.token}: {item.text}" for item in error.questions]
        raise SystemExit(
            "\n".join(
                [
                    f"Stopped: {error}.",
                    *lines,
                    "Run sync again with --same TOKEN if it is the same company, "
                    "or --different TOKEN if not.",
                ]
            )
        ) from None
    except (Stop, ProviderError, ValueError) as error:
        raise SystemExit(f"Stopped: {error}") from None


if __name__ == "__main__":
    main()

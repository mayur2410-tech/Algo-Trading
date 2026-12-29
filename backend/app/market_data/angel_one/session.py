"""The daily login. The PIN and one-time code are used once and never stored."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.models import ProviderSession
from app.market_data.angel_one.client import (
    AngelOneClient,
    Endpoint,
    Refused,
    UnexpectedResponse,
)
from app.market_data.angel_one.settings import AngelOneSettings
from app.market_data.clock import Clock
from app.market_data.provider import AuthenticationExpired, NotConnected, ProviderError

SOURCE = "angel_one"
INDIA = ZoneInfo("Asia/Kolkata")


class LoginRefused(ProviderError):
    """Never retried automatically: repeated failures could lock the account."""


@dataclass(frozen=True, slots=True)
class Tokens:
    jwt: str = field(repr=False)
    refresh: str = field(repr=False)
    feed: str = field(repr=False)
    expires_at: datetime


class TokenStore:
    def __init__(self, engine: AsyncEngine, settings: AngelOneSettings) -> None:
        self._engine = engine
        try:
            self._cipher = Fernet(settings.encryption_key.get_secret_value())
        except ValueError:
            raise ValueError("ANGEL_ONE_ENCRYPTION_KEY is not a valid key") from None

    async def save(self, tokens: Tokens) -> None:
        secret = json.dumps({"jwt": tokens.jwt, "refresh": tokens.refresh, "feed": tokens.feed})
        values = {
            "encrypted_tokens": self._cipher.encrypt(secret.encode()),
            "expires_at": tokens.expires_at,
        }
        async with self._engine.begin() as connection:
            await connection.execute(
                insert(ProviderSession)
                .values(source=SOURCE, **values)
                .on_conflict_do_update(
                    index_elements=["source"], set_=values | {"updated_at": func.now()}
                )
            )

    async def load(self, now: datetime) -> Tokens | None:
        async with AsyncSession(self._engine) as db:
            row = await db.get(ProviderSession, SOURCE)
        if row is None:
            return None
        if row.expires_at <= now:
            await self.delete()
            return None
        try:
            secret = json.loads(self._cipher.decrypt(row.encrypted_tokens))
        except InvalidToken:
            raise NotConnected(
                "the stored session was encrypted with another key; log out, then log in"
            ) from None
        return Tokens(**secret, expires_at=row.expires_at)

    async def delete(self) -> None:
        async with self._engine.begin() as connection:
            await connection.execute(
                delete(ProviderSession).where(ProviderSession.source == SOURCE)
            )


class AngelOneSession:
    def __init__(
        self,
        client: AngelOneClient,
        store: TokenStore,
        settings: AngelOneSettings,
        clock: Clock,
    ) -> None:
        self._client, self._store, self._settings, self._clock = client, store, settings, clock

    async def login(self, pin: str, code: str) -> datetime:
        """Returns when the session ends."""
        if not (pin.isascii() and pin.isdigit()):
            raise LoginRefused("the PIN must contain only digits; nothing was sent")
        if not (code.isascii() and code.isdigit() and len(code) == 6):
            raise LoginRefused("the one-time code must have 6 digits; nothing was sent")
        if await self._store.load(self._clock.now()) is not None:
            raise LoginRefused("already logged in; log out first to start again")
        started = self._clock.now()  # before sending, so midnight is never overestimated
        try:
            data = await self._client.call(
                Endpoint.LOGIN,
                {
                    "clientcode": self._settings.client_code.get_secret_value(),
                    "password": pin,
                    "totp": code,
                },
            )
        except Refused as error:
            raise LoginRefused(
                f"Angel One refused the login (code {error.code}). "
                "Check the client code, PIN, one-time code and API key before trying again"
            ) from None
        except AuthenticationExpired:
            raise LoginRefused("Angel One refused the login. Check the API key") from None
        tokens = _tokens(data, _next_midnight(started))
        await self._store.save(tokens)
        return tokens.expires_at

    async def tokens(self) -> Tokens:
        found = await self._store.load(self._clock.now())
        if found is None:
            raise NotConnected("not logged in to Angel One today")
        return found

    async def refresh(self) -> Tokens:
        current = await self.tokens()
        try:
            data = await self._client.call(
                Endpoint.REFRESH, {"refreshToken": current.refresh}, current.jwt
            )
        except AuthenticationExpired:
            await self._store.delete()
            raise
        # A refresh is not documented to extend the session past midnight.
        renewed = _tokens(data, current.expires_at)
        await self._store.save(renewed)
        return renewed

    async def exchanges(self) -> str:
        """Asks Angel One whether the session works. Personal details are not kept."""
        tokens = await self.tokens()
        try:
            data = await self._client.call(Endpoint.PROFILE, jwt=tokens.jwt)
        except AuthenticationExpired:
            tokens = await self.refresh()
            data = await self._client.call(Endpoint.PROFILE, jwt=tokens.jwt)
        if not isinstance(data, Mapping):
            raise UnexpectedResponse("the profile answer has an unknown format")
        # Shown as sent: the real names differ from the documented "NSE" and "BSE".
        names = re.findall(r"[A-Za-z][A-Za-z_]{1,11}", str(data.get("exchanges") or ""))
        return ", ".join(list(dict.fromkeys(names))[:20]) or "not reported"

    async def logout(self) -> bool:
        """Always forgets the session here. False if Angel One did not confirm it ended."""
        try:
            tokens = await self._store.load(self._clock.now())
        except NotConnected:
            await self._store.delete()
            return False
        if tokens is None:
            return True
        try:
            await self._client.call(
                Endpoint.LOGOUT,
                {"clientcode": self._settings.client_code.get_secret_value()},
                tokens.jwt,
            )
        except AuthenticationExpired:
            return True  # it had already ended
        except ProviderError:
            return False
        finally:
            await self._store.delete()
        return True


def _tokens(data: Any, expires_at: datetime) -> Tokens:
    names = ("jwtToken", "refreshToken", "feedToken")
    if not isinstance(data, Mapping) or not all(
        isinstance(data.get(name), str) and data[name] for name in names
    ):
        raise UnexpectedResponse("the login answer does not contain the documented tokens")
    jwt, refresh, feed = (data[name] for name in names)
    return Tokens(jwt, refresh, feed, expires_at)


def _next_midnight(now: datetime) -> datetime:
    tomorrow = now.astimezone(INDIA).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time(), INDIA)

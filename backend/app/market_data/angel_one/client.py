"""HTTP access to a short, fixed list of Angel One addresses.

The login token also authorizes orders at Angel One, so the limit has to be on our side:
AllowedOnly refuses every request that is not listed in Endpoint before it leaves.
"""

import json
import re
from collections import deque
from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any

import httpx

from app.market_data.angel_one.settings import AngelOneSettings
from app.market_data.clock import Clock
from app.market_data.provider import (
    AuthenticationExpired,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)

API = "apiconnect.angelone.in"
FILES = "margincalculator.angelone.in"
SECOND, HOUR = timedelta(seconds=1), timedelta(hours=1)
MEGABYTE = 1024 * 1024
RETRY_AFTER = timedelta(minutes=1)  # not documented; our own cautious choice

EXPIRED = {"AG8001", "AG8002", "AG8003", "AB8050", "AB8051", "AB1010", "AB1011"}
TEMPORARY = {"AB1004", "AB2001"}


class Endpoint(Enum):
    """Everything this platform may call. An order address must never be added here."""

    LOGIN = ("POST", API, "/rest/auth/angelbroking/user/v1/loginByPassword")
    REFRESH = ("POST", API, "/rest/auth/angelbroking/jwt/v1/generateTokens")
    PROFILE = ("GET", API, "/rest/secure/angelbroking/user/v1/getProfile")
    LOGOUT = ("POST", API, "/rest/secure/angelbroking/user/v1/logout")
    INSTRUMENTS = ("GET", FILES, "/OpenAPI_File/files/OpenAPIScripMaster.json")

    def __init__(self, method: str, host: str, path: str) -> None:
        self.method, self.host, self.path = method, host, path

    @property
    def url(self) -> str:
        return f"https://{self.host}{self.path}"


# From the RateLimit page. The file has no published limit; one per second is our choice.
LIMITS: Mapping[Endpoint, tuple[tuple[int, timedelta], ...]] = {
    Endpoint.LOGIN: ((1, SECOND),),
    Endpoint.REFRESH: ((1, SECOND), (1000, HOUR)),
    Endpoint.PROFILE: ((3, SECOND), (1000, HOUR)),
    Endpoint.LOGOUT: ((1, SECOND),),
    Endpoint.INSTRUMENTS: ((1, SECOND),),
}


class BlockedRequest(RuntimeError):
    """Something tried to reach an address that is not allowed."""


class Refused(ProviderError):
    """Angel One understood the request and said no."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Angel One refused the request (code {code})")


class UnexpectedResponse(ProviderError):
    """The answer does not look like the documentation."""


class AllowedOnly(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if (
            url.scheme != "https"
            or url.port is not None
            or not any(
                (request.method, url.host, url.raw_path) == (e.method, e.host, e.path.encode())
                for e in Endpoint
            )
        ):
            raise BlockedRequest(f"{request.method} {url.host}{url.path} is not allowed")
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


class Pacer:
    """Waits so that no limit is exceeded. Counts only requests made by this process."""

    def __init__(
        self, clock: Clock, limits: Mapping[Endpoint, tuple[tuple[int, timedelta], ...]] = LIMITS
    ) -> None:
        self._clock, self._limits = clock, limits
        self._sent: dict[Endpoint, deque[datetime]] = {
            endpoint: deque(maxlen=max(count for count, _ in rules))
            for endpoint, rules in limits.items()
        }

    async def wait(self, endpoint: Endpoint) -> None:
        sent = self._sent[endpoint]
        ready = [
            sent[-count] + period for count, period in self._limits[endpoint] if len(sent) >= count
        ]
        if ready:
            await self._clock.sleep_until(max(ready))
        sent.append(self._clock.now())


class AngelOneClient:
    def __init__(
        self,
        settings: AngelOneSettings,
        clock: Clock,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._pacer = Pacer(clock)
        self._http = httpx.AsyncClient(
            transport=AllowedOnly(transport or httpx.AsyncHTTPTransport()),
            timeout=30,
            follow_redirects=False,
            trust_env=False,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def call(
        self, endpoint: Endpoint, body: Mapping[str, str] | None = None, jwt: str | None = None
    ) -> Any:
        """The `data` part of a successful answer."""
        headers = {
            "Accept": "application/json",
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-ClientLocalIP": self._settings.local_ip,
            "X-ClientPublicIP": self._settings.public_ip,
            "X-MACAddress": self._settings.mac_address,
            "X-PrivateKey": self._settings.api_key.get_secret_value(),
        }
        if jwt is not None:
            headers["Authorization"] = f"Bearer {jwt.removeprefix('Bearer ')}"
        answer = parse_json(await self._send(endpoint, headers, body, MEGABYTE))
        if not isinstance(answer, dict) or "status" not in answer:
            raise UnexpectedResponse("Angel One sent an answer in an unknown format")
        # The documentation shows failures both as false and as the text "false".
        if str(answer["status"]).lower() == "true":
            return answer.get("data")
        code = str(answer.get("errorcode"))
        if not re.fullmatch(r"[A-Z]{2}\d{4}", code):
            code = "unknown"  # never repeat unexpected text from outside
        if code in EXPIRED:
            raise AuthenticationExpired(f"the Angel One session is no longer valid (code {code})")
        if code in TEMPORARY:
            raise ProviderUnavailable(f"Angel One had an internal problem (code {code})")
        raise Refused(code)

    async def download_instruments(self) -> bytes:
        """The public instrument file. No credentials are sent with it."""
        return await self._send(Endpoint.INSTRUMENTS, {}, None, 200 * MEGABYTE)

    async def _send(
        self,
        endpoint: Endpoint,
        headers: Mapping[str, str],
        body: Mapping[str, str] | None,
        max_size: int,
    ) -> bytes:
        await self._pacer.wait(endpoint)
        content = bytearray()
        try:
            async with self._http.stream(
                endpoint.method, endpoint.url, headers=dict(headers), json=body
            ) as response:
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > max_size:
                        raise UnexpectedResponse("Angel One sent far more data than expected")
        except httpx.HTTPError as error:
            # `from None`: the original error carries the request and its secret headers.
            raise ProviderUnavailable(f"no answer ({type(error).__name__})") from None
        status = response.status_code
        if status == 429 or (status == 403 and b"exceeding" in content.lower()):
            raise RateLimited(RETRY_AFTER)
        if status == 401:
            raise AuthenticationExpired("the Angel One session is no longer valid (HTTP 401)")
        if status >= 500:
            raise ProviderUnavailable(f"Angel One is unavailable (HTTP {status})")
        if status != 200:
            raise UnexpectedResponse(f"Angel One answered with HTTP {status}")
        return bytes(content)


def parse_json(content: bytes) -> Any:
    try:
        return json.loads(content, parse_float=Decimal)
    except (ValueError, RecursionError):
        raise UnexpectedResponse("Angel One sent something that is not JSON") from None

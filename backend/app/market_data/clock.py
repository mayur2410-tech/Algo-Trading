"""Time is passed in, so tests and replays never depend on the machine's clock."""

import asyncio
from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...

    async def sleep_until(self, instant: datetime) -> None: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, instant: datetime) -> None:
        # Loop because a sleep may wake early or the system clock may be adjusted.
        while (remaining := (instant - self.now()).total_seconds()) > 0:  # noqa: ASYNC110
            await asyncio.sleep(remaining)


class SimulatedClock:
    """Jumps straight to the requested time."""

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("Times must include a time zone")
        self._now = start.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    async def sleep_until(self, instant: datetime) -> None:
        self._now = max(self._now, instant.astimezone(UTC))
        await asyncio.sleep(0)

"""Data sources approved for storage. Anything not listed here cannot be imported or read."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache

from app.market_data.clock import Clock
from app.market_data.provider import MarketDataProvider
from app.market_data.sessions import SessionCalendar, synthetic_calendar
from app.market_data.synthetic import SOURCE as SYNTHETIC
from app.market_data.synthetic import SyntheticProvider


@dataclass(frozen=True, slots=True)
class Source:
    calendar: Callable[[], SessionCalendar]
    provider: Callable[[SessionCalendar, Clock], MarketDataProvider]


# Adding a source needs the owner's confirmation that its data may be stored and displayed.
SOURCES: Mapping[str, Source] = {
    SYNTHETIC: Source(lru_cache(maxsize=1)(synthetic_calendar), SyntheticProvider),
}

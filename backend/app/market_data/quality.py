"""Checks a series of candles against the calendar. Problems are reported, never repaired."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.market_data.models import Candle, CandleStatus
from app.market_data.sessions import SessionCalendar


class IssueCode(StrEnum):
    MISSING = "missing"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"  # same minute and revision, different values: neither is trusted
    OUT_OF_ORDER = "out_of_order"
    OUTSIDE_SESSION = "outside_session"
    OUTSIDE_RANGE = "outside_range"
    NOT_FINAL = "not_final"


@dataclass(frozen=True, slots=True)
class Issue:
    code: IssueCode
    open_time: datetime


@dataclass(frozen=True, slots=True)
class CheckedSeries:
    """`candles` holds one trusted candle per minute, in time order. Gaps stay gaps."""

    candles: tuple[Candle, ...]
    issues: tuple[Issue, ...]

    @property
    def complete(self) -> bool:
        """Every tradable minute in the range has a trusted candle."""
        blocking = {IssueCode.MISSING, IssueCode.CONFLICT}
        return not any(issue.code in blocking for issue in self.issues)


def check_series(
    candles: Iterable[Candle], calendar: SessionCalendar, start: datetime, end: datetime
) -> CheckedSeries:
    expected = set(calendar.minutes_between(start, end))
    issues: list[Issue] = []
    chosen: dict[datetime, Candle] = {}
    conflicts: dict[datetime, int] = {}  # minute -> revision in conflict
    series: tuple[str, str, str] | None = None
    previous: datetime | None = None

    for candle in candles:
        identity = (candle.instrument_id, candle.timeframe, candle.source)
        if series is not None and identity != series:
            raise ValueError("A series holds one instrument, timeframe and source")
        series = identity
        at = candle.open_time

        if previous is not None and at < previous:
            issues.append(Issue(IssueCode.OUT_OF_ORDER, at))
        previous = at if previous is None else max(previous, at)

        if not start <= at < end:
            issues.append(Issue(IssueCode.OUTSIDE_RANGE, at))
        elif at not in expected:
            issues.append(Issue(IssueCode.OUTSIDE_SESSION, at))
        elif candle.status is CandleStatus.PROVISIONAL:
            issues.append(Issue(IssueCode.NOT_FINAL, at))
        elif (current := chosen.get(at)) is None or candle.revision > current.revision:
            chosen[at] = candle
        elif candle == current:
            issues.append(Issue(IssueCode.DUPLICATE, at))
        elif candle.revision == current.revision:
            conflicts[at] = candle.revision
        # An older revision arriving late is simply superseded.

    # A newer revision settles an earlier conflict.
    for at, revision in conflicts.items():
        if chosen[at].revision == revision:
            del chosen[at]
            issues.append(Issue(IssueCode.CONFLICT, at))
    unresolved = {issue.open_time for issue in issues if issue.code is IssueCode.CONFLICT}
    issues.extend(Issue(IssueCode.MISSING, at) for at in expected - chosen.keys() - unresolved)
    issues.sort(key=lambda issue: (issue.open_time, issue.code))
    return CheckedSeries(tuple(chosen[at] for at in sorted(chosen)), tuple(issues))

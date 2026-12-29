"""Import, storage and the candle API, on PostgreSQL with synthetic data."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.api.market_data import get_clock
from app.market_data import cli
from app.market_data.clock import SimulatedClock
from app.market_data.importer import Importer, ImportRefused, ImportRequest, _chunks
from app.market_data.models import Candle, CandleStatus
from app.market_data.provider import ProviderUnavailable
from app.market_data.sessions import CalendarOutOfRange, synthetic_calendar
from app.market_data.synthetic import INSTRUMENTS, Faults, SyntheticProvider

IST = timezone(timedelta(hours=5, minutes=30))
CALENDAR = synthetic_calendar()
ALPHA, BRAVO = INSTRUMENTS[0], INSTRUMENTS[1]
MONDAY = date(2026, 12, 28)
NOW = datetime(2026, 12, 29, 5, 0, tzinfo=UTC)  # Tuesday 10:30 in India
OPEN = datetime(2026, 12, 28, 3, 45, tzinfo=UTC)
CLOSE = OPEN + timedelta(minutes=375)
MINUTE = timedelta(minutes=1)
COUNT = "SELECT count(*) AS n FROM candles"


class Edited(SyntheticProvider):
    """Changes the candles a provider returns and records what was requested."""

    def __init__(self, *args, edit=lambda candles: candles, fail_on=None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.edit, self.fail_on, self.requests = edit, fail_on, []

    async def fetch_candles(self, instrument_id, timeframe, start, end) -> Sequence[Candle]:
        self.requests.append((instrument_id, start, end))
        if len(self.requests) == self.fail_on:
            raise RuntimeError("provider broke")
        return self.edit(await super().fetch_candles(instrument_id, timeframe, start, end))


@pytest.fixture
def load(app):
    async def do(first=MONDAY, last=None, *, symbols=("SYN-ALPHA",), now=NOW, edit=None,
                 fail_on=None, faults=None, provider=None, **options):  # fmt: skip
        clock = SimulatedClock(now)
        provider = provider or Edited(
            CALENDAR, clock, faults=faults, fail_on=fail_on, edit=edit or (lambda c: c)
        )
        request = ImportRequest(first, last or first, frozenset(symbols), **options)
        summary = await Importer(app.state.engine, provider, CALENDAR, clock).run(request)
        summary_requests = getattr(provider, "requests", [])
        return summary, summary_requests

    return do


@pytest.fixture
async def api(app, register):
    app.dependency_overrides[get_clock] = lambda: SimulatedClock(NOW)
    account = await register()

    async def get(timeframe="1m", start=OPEN, end=CLOSE, instrument=ALPHA.id, status=200, **extra):
        params = {"timeframe": timeframe, "start": start.isoformat(), "end": end.isoformat()}
        response = await account.client.get(
            f"/api/v1/market-data/instruments/{instrument}/candles", params=params | extra
        )
        assert response.status_code == status, response.text
        return response.json()

    yield get
    app.dependency_overrides.clear()


def at(clock: str, day: str = "2026-12-28") -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=IST).astimezone(UTC)


def iso(instant: datetime) -> str:
    return instant.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Import ---


async def test_import_is_exact_and_repeatable(load, execute):
    summary, _ = await load()
    assert (summary.days, summary.inserted, summary.missing) == (1, 375, 0)
    first = (await execute("SELECT * FROM candles ORDER BY open_time LIMIT 1"))[0]
    # The same reference candle as in test_synthetic_provider.py.
    assert first["open_time"] == OPEN
    assert [str(first[k]) for k in ("open", "high", "low", "close")] == [
        "101.40", "101.45", "101.25", "101.35",
    ]  # fmt: skip
    assert first["volume"] == 2363

    before = await execute("SELECT * FROM candles ORDER BY open_time")
    again, requests = await load()
    assert (again.days, again.skipped_days, requests) == (0, 1, [])
    refreshed, _ = await load(refresh=True)
    assert (refreshed.inserted, refreshed.unchanged) == (0, 375)
    assert await execute("SELECT * FROM candles ORDER BY open_time") == before


async def test_all_instruments_by_default_and_bad_requests_refused(load, execute):
    summary, _ = await load(symbols=())
    assert summary.inserted == 10 * 375
    with pytest.raises(ImportRefused, match="SYN-NOPE"):
        await load(symbols=("SYN-NOPE",))
    with pytest.raises(ImportRefused, match="after the last"):
        await load(date(2026, 12, 29), MONDAY)
    with pytest.raises(CalendarOutOfRange):
        await load(date(2025, 12, 31), MONDAY)


async def test_long_ranges_are_split_to_the_provider_limit(load):
    summary, requests = await load(date(2026, 9, 1), date(2026, 11, 30))
    assert len(requests) == 3  # 91 days in windows of at most 30
    assert all(end - start <= timedelta(days=30) for _, start, end in requests)
    assert summary.missing == 0
    # Holiday on 18 November, special Saturday on 21 November.
    assert summary.days == sum(
        1 for n in range(91) if CALENDAR.sessions_on(date(2026, 9, 1) + timedelta(n))
    )


def test_chunks():
    days = [date(2026, 1, 1) + timedelta(n) for n in (0, 1, 4, 5, 6)]
    assert _chunks(days, 5) == [days[:3], days[3:]]
    assert _chunks([], 5) == []


async def test_stopped_import_resumes_where_it_left_off(load, execute):
    span = (date(2026, 12, 21), date(2026, 12, 24))
    with pytest.raises(RuntimeError):
        await load(*span, chunk_days=1, fail_on=3)
    run = (await execute("SELECT * FROM import_runs"))[0]
    assert (run["status"], run["error"], run["days"]) == ("failed", "RuntimeError", 2)
    assert run["finished_at"] is not None

    summary, requests = await load(*span, chunk_days=1)
    assert (len(requests), summary.skipped_days, summary.inserted) == (2, 2, 750)
    assert (await execute(COUNT))[0]["n"] == 4 * 375


async def test_a_killed_import_is_marked_as_interrupted(load, execute):
    await execute(
        "INSERT INTO import_runs (id, source, first_day, last_day, status, days, inserted,"
        " corrected, unchanged, rejected) VALUES (gen_random_uuid(), 'synthetic', '2026-01-01',"
        " '2026-01-01', 'running', 0, 0, 0, 0, 0)"
    )
    await load()
    runs = await execute("SELECT status, error FROM import_runs ORDER BY first_day")
    assert [tuple(r.values()) for r in runs] == [("failed", "Interrupted"), ("succeeded", None)]


async def test_only_one_import_at_a_time(load):
    entered, release = asyncio.Event(), asyncio.Event()

    class Slow(SyntheticProvider):
        async def connect(self) -> None:
            entered.set()
            await release.wait()
            await super().connect()

    running = asyncio.create_task(load(provider=Slow(CALENDAR, SimulatedClock(NOW))))
    await entered.wait()
    try:
        with pytest.raises(ImportRefused, match="another"):
            await load()
    finally:
        release.set()
    assert (await running)[0].inserted == 375
    await load(refresh=True)  # the lock was released


async def test_temporary_provider_problems_are_retried(load):
    summary, _ = await load(faults=Faults(rate_limited_requests=2, expire_after_requests=1))
    assert summary.inserted == 375


async def test_lasting_provider_problems_fail_the_import(load, execute):
    with pytest.raises(ProviderUnavailable):
        await load(faults=Faults(unavailable=True))
    assert (await execute("SELECT error FROM import_runs"))[0]["error"] == "ProviderUnavailable"
    assert (await execute(COUNT))[0]["n"] == 0


async def test_corrections_replace_and_keep_the_old_version(load, execute):
    await load()
    minute = at("10:00")
    summary, _ = await load(refresh=True, faults=Faults(corrected=frozenset({minute})))
    assert (summary.corrected, summary.unchanged) == (1, 374)
    current = (await execute("SELECT * FROM candles WHERE open_time = :at", at=minute))[0]
    old = (await execute("SELECT * FROM replaced_candles"))[0]
    assert (current["revision"], current["status"]) == (2, "corrected")
    assert (old["revision"], old["status"], old["open_time"]) == (1, "final", minute)
    assert current["volume"] == old["volume"] + 1

    # The older version arriving again must not undo the correction.
    await load(refresh=True)
    assert await execute("SELECT * FROM candles WHERE open_time = :at", at=minute) == [current]
    assert len(await execute("SELECT * FROM replaced_candles")) == 1


def changed(minute: datetime, **changes):
    def edit(candles):
        return [
            Candle.model_validate(c.model_dump() | changes) if c.open_time == minute else c
            for c in candles
        ]

    return edit


async def test_unexplained_changes_are_reported_and_not_stored(load, execute, api):
    await load()
    minute = at("10:00")
    stored = await execute("SELECT * FROM candles WHERE open_time = :at", at=minute)
    summary, _ = await load(refresh=True, edit=changed(minute, volume=1))
    assert summary.conflicts == 1
    assert await execute("SELECT * FROM candles WHERE open_time = :at", at=minute) == stored

    page = await api()
    assert len(page["candles"]) == 375
    assert page["quality"] == {"complete": False, "gaps": [], "disputed": [iso(minute)]}

    # Asked again without --refresh, because the day is not settled. Agreement clears it.
    summary, requests = await load()
    assert (len(requests), summary.conflicts) == (1, 0)
    assert (await api())["quality"]["complete"]


async def test_a_self_contradicting_response_stores_nothing_for_that_minute(load, api):
    minute = at("10:00")
    await load(edit=lambda c: [*c, *(x for x in changed(minute, volume=1)(c)
                                     if x.open_time == minute)])  # fmt: skip
    page = await api()
    assert len(page["candles"]) == 374
    assert [(g["reason"], g["start"]) for g in page["quality"]["gaps"]] == [
        ("conflict", iso(minute))
    ]


async def test_unsettled_and_out_of_session_candles_are_not_stored(load, execute):
    def edit(candles):
        early = {"open_time": OPEN - MINUTE, "close_time": OPEN}
        return [
            Candle.model_validate(candles[0].model_dump() | early),
            Candle.model_validate(candles[0].model_dump() | {"status": CandleStatus.PROVISIONAL}),
            *candles[1:],
        ]

    summary, _ = await load(edit=edit)
    assert (summary.inserted, summary.rejected, summary.missing) == (374, 2, 1)


async def test_candles_for_another_instrument_stop_the_import(load, execute):
    def edit(candles):
        return [c.model_copy(update={"instrument_id": BRAVO.id}) for c in candles]

    with pytest.raises(ValueError, match="something else"):
        await load(edit=edit)
    assert (await execute(COUNT))[0]["n"] == 0


async def test_database_refuses_impossible_candles(load, execute):
    await load()
    for change in ("high = low - 1", "volume = -1", "revision = 2", "status = 'provisional'"):
        with pytest.raises(IntegrityError):
            await execute(f"UPDATE candles SET {change}")  # noqa: S608


# --- API ---


async def test_candles_need_a_signed_in_user(client):
    for path in ("", f"/{ALPHA.id}/candles"):
        assert (await client.get(f"/api/v1/market-data/instruments{path}")).status_code == 401


async def test_instruments_show_what_is_imported(load, api, register):
    await load(date(2026, 12, 24), MONDAY)
    account = await register()
    found = (await account.client.get("/api/v1/market-data/instruments")).json()
    assert len(found) == 10
    assert found[0] == {
        "id": ALPHA.id, "symbol": "SYN-ALPHA", "name": ALPHA.name, "exchange": "NSE",
        "tick_size": "0.05", "lot_size": 1, "source": "synthetic",
        "imported_from": "2026-12-24", "imported_to": "2026-12-28",
    }  # fmt: skip
    assert found[1]["imported_from"] is None


async def test_minute_candles(load, api):
    await load()
    page = await api()
    assert (page["source"], page["timeframe"], page["symbol"]) == ("synthetic", "1m", "SYN-ALPHA")
    assert page["quality"] == {"complete": True, "gaps": [], "disputed": []}
    assert page["next_start"] is None
    assert page["candles"][0] == {
        "open_time": iso(OPEN), "close_time": iso(OPEN + MINUTE),
        "open": "101.40", "high": "101.45", "low": "101.25", "close": "101.35", "volume": 2363,
        "status": "final", "minutes": 1, "expected_minutes": 1, "complete": True,
    }  # fmt: skip


@pytest.mark.parametrize("timeframe", ["3m", "5m", "10m", "15m", "30m", "1h"])
async def test_larger_candles_agree_with_the_minutes(load, api, timeframe):
    await load()
    minutes = (await api())["candles"]
    larger = (await api(timeframe))["candles"]
    assert sum(c["minutes"] for c in larger) == 375
    for item in larger:
        inside = [m for m in minutes if item["open_time"] <= m["open_time"] < item["close_time"]]
        assert item["complete"] and item["minutes"] == len(inside)
        assert item["open"] == inside[0]["open"] and item["close"] == inside[-1]["close"]
        assert Decimal(item["high"]) == max(Decimal(m["high"]) for m in inside)
        assert Decimal(item["low"]) == min(Decimal(m["low"]) for m in inside)
        assert item["volume"] == sum(m["volume"] for m in inside)


async def test_paging_returns_everything_once(load, api):
    await load(date(2026, 12, 24), MONDAY)
    start = at("09:15", "2026-12-24")
    whole = (await api("5m", start=start))["candles"]
    collected, pages, cursor = [], 0, start
    while cursor:
        page = await api("5m", start=cursor, limit=40)
        collected += page["candles"]
        pages += 1
        cursor = page["next_start"] and datetime.fromisoformat(page["next_start"])
    assert collected == whole and len(whole) == 225 and pages == 6


async def test_one_request_reads_a_limited_number_of_minutes(load, api):
    # 600 hours would need far more than 20,000 minutes.
    page = await api("1h", start=at("09:15", "2026-01-01"), limit=1000, status=404)
    await load()
    page = await api("1h", start=at("09:15", "2026-01-01"), limit=1000)
    assert page["next_start"] is not None
    assert sum(g["minutes"] for g in page["quality"]["gaps"]) <= 20_000


async def test_gaps_say_why(load, api):
    missing = frozenset({at("10:00"), at("10:01"), at("11:00")})
    await load(faults=Faults(missing=missing))
    page = await api("5m", start=at("09:15", "2026-12-24"))
    gaps = [(g["reason"], g["start"], g["minutes"]) for g in page["quality"]["gaps"]]
    assert gaps == [
        ("not_imported", iso(at("09:15", "2026-12-24")), 375),
        ("not_imported", iso(at("09:15", "2026-12-25")), 375),
        ("no_data", iso(at("10:00")), 2),
        ("no_data", iso(at("11:00")), 1),
    ]
    partial = [c for c in page["candles"] if not c["complete"]]
    assert [(c["open_time"], c["minutes"]) for c in partial] == [
        (iso(at("10:00")), 3),
        (iso(at("11:00")), 4),
    ]


async def test_missing_minutes_are_asked_for_again(load, api):
    await load(faults=Faults(missing=frozenset({at("10:00")})))
    summary, _ = await load()
    assert (summary.inserted, summary.unchanged) == (1, 374)
    assert (await api())["quality"]["complete"]


async def test_unfinished_candles_are_held_back(load, api):
    # It is 10:30 on Tuesday. The last two minutes are left for the provider to settle.
    today = date(2026, 12, 29)
    await load(today)
    window = {"start": at("09:15", "2026-12-29"), "end": at("15:30", "2026-12-29")}
    minutes = await api(**window)
    assert minutes["candles"][-1]["open_time"] == iso(at("10:27", "2026-12-29"))
    assert [(g["reason"], g["minutes"]) for g in minutes["quality"]["gaps"]] == [
        ("not_imported", 2)
    ]
    # 10:15-10:30 has closed but is only partly imported, so it is not shown.
    larger = await api("15m", **window)
    assert larger["candles"][-1]["close_time"] == iso(at("10:15", "2026-12-29"))

    # The rest arrives with a later import of the same day.
    summary, _ = await load(today, now=NOW + timedelta(hours=8))
    assert summary.inserted == 375 - 73
    assert (await api("15m", **window))["candles"][-1]["close_time"] == iso(
        at("10:30", "2026-12-29")
    )


async def test_earlier_closing_hours_are_not_a_gap(load, api):
    day = date(2026, 11, 16)
    await load(day, symbols=("SYN-ALPHA", "SYN-BRAVO"))
    window = {"start": at("09:15", "2026-11-16"), "end": at("16:00", "2026-11-16")}
    for instrument, minutes in ((ALPHA, 360), (BRAVO, 375)):
        page = await api(instrument=instrument.id, **window)
        assert len(page["candles"]) == minutes and page["quality"]["complete"]


async def test_bad_requests(load, api, register):
    await load()
    assert (await api(instrument="nope", status=404))["error"]["code"] == "not_found"
    assert (await api(start=CLOSE, end=OPEN, status=422))["error"]["code"] == "invalid_range"
    outside = await api(start=at("09:15", "2020-01-01"), status=422)
    assert outside["error"]["code"] == "dates_not_covered"
    await api(start=OPEN.replace(tzinfo=None), status=422)
    await api(timeframe="2m", status=422)
    await api(limit=1001, status=422)
    await api(limit=0, status=422)
    await api(start=datetime.min.replace(tzinfo=UTC), status=422)


async def test_sources_that_are_not_approved_stay_hidden(load, execute, api, register):
    await load()
    await execute("UPDATE instruments SET source = 'other' WHERE id = :id", id=ALPHA.id)
    await api(status=404)
    account = await register()
    found = (await account.client.get("/api/v1/market-data/instruments")).json()
    assert ALPHA.id not in {item["id"] for item in found}


# --- Command line ---


async def test_command_line_import(app, execute, capsys):
    arguments = ["import", "--source", "synthetic", "--from", "2026-12-24", "--to", "2026-12-24"]
    await asyncio.to_thread(cli.main, [*arguments, "--symbols", "SYN-ALPHA"])
    await asyncio.to_thread(cli.main, ["runs"])
    output = capsys.readouterr().out
    assert "375 new" in output and "succeeded" in output
    with pytest.raises(SystemExit, match="unknown symbols"):
        await asyncio.to_thread(cli.main, [*arguments, "--symbols", "NOPE"])


def test_command_line_only_offers_approved_sources():
    with pytest.raises(SystemExit):
        cli.main(["import", "--source", "angel_one", "--from", "2026-12-24", "--to", "2026-12-24"])

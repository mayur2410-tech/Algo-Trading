# Market Data Module

Status: Phases 1A and 1C, **verified on synthetic data only**. Angel One login and stock list (1B) are built but switched off; see [ANGEL_ONE.md](integrations/ANGEL_ONE.md#login-and-stock-list-phase-1b). No live feed or background worker. Code is in `backend/app/market_data/`.

| File | Contains |
|---|---|
| `models.py` | `Instrument`, `Candle`, `Snapshot`, `parse_candle()` |
| `sessions.py` | `SessionCalendar` and the synthetic test calendar |
| `quality.py` | `check_series()` and its issue codes |
| `provider.py` | `MarketDataProvider`, its errors, `load_history()` |
| `synthetic.py` | `SyntheticProvider`, `Faults` |
| `clock.py` | `SystemClock`, `SimulatedClock` |
| `sources.py` | The sources approved for storage and display |
| `importer.py`, `cli.py` | Import into PostgreSQL, and the operator command |
| `aggregation.py` | Larger candles built from 1-minute candles |
| `reader.py` | Pages of stored candles with their gaps |
| `angel_one/` | Angel One login and stock list |

## Rules
- **Candles** are identified by open time; close time is exclusive. Times are UTC. Prices are decimals, and floats are refused.
- **Status:** `provisional` may change and must never drive a decision. `final` is settled. `corrected` replaces a final candle and has a revision above 1.
- **Impossible data** is rejected by `parse_candle()` with reason codes. Nothing is repaired or filled in.
- **Consumers call `load_history()`**, not `fetch_candles()`, so gaps, duplicates and conflicts are always reported. Check `complete` before relying on a range.
- **Conflicts:** two different versions of a minute with the same revision are both dropped until a newer revision settles it.
- **Calendars** refuse dates they do not cover. An incomplete holiday list must fail, not guess.
- **Closing hours differ by instrument and date.** Always use `calendar.for_instrument(instrument)`; `load_history()` does this itself. Eligibility is stored as it is today, without history.
- **Snapshots** cannot provide a true minute high, low or volume. `day_volume` is cumulative.

## Synthetic data
Ten invented instruments (`SYN-ALPHA` to `SYN-JULIET`), all labelled `synthetic`. A candle depends only on the seed, instrument, day and calendar. Days are generated independently, so prices jump between sessions; do not use it to judge a strategy.

`synthetic_calendar.json` contains **invented holidays**, not the NSE calendar. Every second instrument is marked for the closing auction and closes at 15:15 from 3 August to 6 December 2026, like the real change.

```python
clock = SimulatedClock(datetime(2026, 12, 29, 5, 0, tzinfo=UTC))
provider = SyntheticProvider(synthetic_calendar(), clock, faults=Faults(rate_limited_requests=1))
```

`Faults` can inject missing, duplicated, corrected and late candles, an outage, rate limits, an expired session and a stream disconnect.

## Importing
There is no web route for imports: every account owns only its own workspace, and market data is shared by all.

```powershell
docker compose exec api python -m app.market_data.cli import --source synthetic --from 2026-12-01 --to 2026-12-28
```

Add `--symbols SYN-ALPHA,SYN-BRAVO` for some instruments, or `--refresh` to ask again for complete days. `runs` in place of `import ...` lists the last ten imports.

- Only 1-minute candles are stored. The last 2 minutes are left for a later import, because providers publish late.
- Requests cover at most 30 days. Each is saved on its own, so a stopped import continues where it ended when repeated.
- Complete days are skipped. Days with missing or disputed minutes are asked for again.
- A higher revision replaces a candle, and the old version moves to `replaced_candles`. A different value **without** a higher revision is not stored: the minute is reported as disputed.
- Rate limits, outages and expired sessions are retried up to 5 times. Only one import per source runs at a time.

| Table | Holds |
|---|---|
| `instruments` | Instruments and their source |
| `candles` | Current version of each 1-minute candle |
| `replaced_candles` | Earlier versions |
| `import_runs` | One row per import, with its result |
| `import_days` | How far each day was requested, what was missing or disputed |
| `instrument_syncs` | One row per stock list update |
| `provider_sessions` | Encrypted provider login |

## Reading
Both routes need a signed-in user and only read.

| Route | Returns |
|---|---|
| `GET /api/v1/market-data/instruments` | Instruments and the dates imported |
| `GET /api/v1/market-data/instruments/{id}/candles` | Candles for `timeframe`, `start`, `end`, `limit` |

- `timeframe`: `1m` (default), `3m`, `5m`, `10m`, `15m`, `30m`, `1h`. Larger ones are built on request, start at the session open and never cross a break. The hour from 15:15 is short and still complete.
- `start` is included, `end` is not, and both need a time zone. Prices are strings, so no digits are lost.
- `limit` is 500 by default and at most 1,000. It counts time slots, including empty ones, so a page can hold fewer candles. Continue with `next_start` until it is null.
- Candles that have not finished, or are only partly imported, are not returned.
- `complete: false` on a candle means some of its minutes are missing. **Do not use it for a decision.**
- `quality` describes the page: `gaps` with a reason (`not_imported`, `no_data`, `conflict`) and `disputed` minutes. `no_data` cannot tell "no trades" from a gap at the provider.

There are no daily candles yet: an official daily close is not the last 1-minute close.

## Adding a provider
1. Implement `MarketDataProvider`. It has no order functions, and a test fails if a public member is added.
2. Translate provider failures into the errors in `provider.py`.
3. Add it to `sources.py` once the owner confirms its data may be stored and shown.
4. Subclass `ProviderContract` from `backend/tests/provider_contract.py` and make it pass using recorded fixtures.

## Left for later subphases
- **1B:** the live check, and the owner's review of the draft NSE calendar
- **Next, needs approval:** real candles from Angel One
- **1D:** real live feed, reconnect and backoff, reconciliation of provisional candles, stale-feed detection and events

The interface may change slightly once real responses have been recorded.

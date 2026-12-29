# Market Data Module

Status: Phase 1A. Library code only: no database tables, API routes, workers or external connections. Code is in `backend/app/market_data/`.

| File | Contains |
|---|---|
| `models.py` | `Instrument`, `Candle`, `Snapshot`, `parse_candle()` |
| `sessions.py` | `SessionCalendar` and the synthetic test calendar |
| `quality.py` | `check_series()` and its issue codes |
| `provider.py` | `MarketDataProvider`, its errors, `load_history()` |
| `synthetic.py` | `SyntheticProvider`, `Faults` |
| `clock.py` | `SystemClock`, `SimulatedClock` |

## Rules
- **Candles** are identified by open time; close time is exclusive. Times are UTC. Prices are decimals, and floats are refused.
- **Status:** `provisional` may change and must never drive a decision. `final` is settled. `corrected` replaces a final candle and has a revision above 1.
- **Impossible data** is rejected by `parse_candle()` with reason codes. Nothing is repaired or filled in.
- **Consumers call `load_history()`**, not `fetch_candles()`, so gaps, duplicates and conflicts are always reported. Check `complete` before relying on a range.
- **Conflicts:** two different versions of a minute with the same revision are both dropped until a newer revision settles it.
- **Calendars** refuse dates they do not cover. An incomplete holiday list must fail, not guess.
- **Snapshots** cannot provide a true minute high, low or volume. `day_volume` is cumulative.

## Synthetic data
Ten invented instruments (`SYN-ALPHA` to `SYN-JULIET`), all labelled `synthetic`. A candle depends only on the seed, instrument, day and calendar. Days are generated independently, so prices jump between sessions; do not use it to judge a strategy.

`synthetic_calendar.json` contains **invented holidays**, not the NSE calendar.

```python
clock = SimulatedClock(datetime(2026, 12, 29, 5, 0, tzinfo=UTC))
provider = SyntheticProvider(synthetic_calendar(), clock, faults=Faults(rate_limited_requests=1))
```

`Faults` can inject missing, duplicated, corrected and late candles, an outage, rate limits, an expired session and a stream disconnect.

## Adding a provider
1. Implement `MarketDataProvider`. It has no order functions, and a test fails if a public member is added.
2. Translate provider failures into the errors in `provider.py`.
3. Subclass `ProviderContract` from `backend/tests/provider_contract.py` and make it pass using recorded fixtures.

## Left for later subphases
- **1B:** Angel One login, instrument master and provider token mapping
- **1C:** storage, candle API, larger timeframes, and an official holiday calendar
- **1D:** real live feed, reconnect and backoff, reconciliation of provisional candles, stale-feed detection and events

The interface may change slightly once Angel One's documentation is available.

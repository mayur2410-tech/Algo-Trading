# Angel One SmartAPI — Market Data Integration

## Purpose and boundary
Angel One is the proposed provider for accurate historical intraday OHLCV and authorized market data during private development/testing. It is not the paper broker. No real order APIs or credentials required for paper MVP. Do not assume personal account data can be displayed/redistributed to SaaS customers or used for public simulation; verify permitted collection, retention, display, AI processing and usage first.

## Historical candle API
Historical API provides candles for stocks, indices and other instruments using the exchange parameter. Both endpoints below were supplied in the discussion and also appear in Angel One docs; verify current API contract before implementing.

| Network | Historical candle endpoint |
|---|---|
| IPv4 only | https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData |
| IPv4/IPv6 | https://apiconnect-v2.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData |

Method: POST. See [Findings from the official documentation](#findings-from-the-official-documentation) for the request, response, limits and login.

### Exchange constants
| Value | Segment |
|---|---|
| NSE | NSE stocks and indices |
| NFO | NSE futures and options |
| BSE | BSE stocks and indices |
| BFO | BSE futures and options |
| MCX | Commodities |

MVP restricts to approved NSE cash equity scope; do not build all segments now.

### Interval constants
| Value | Timeframe |
|---|---|
| ONE_MINUTE | 1 minute |
| THREE_MINUTE | 3 minutes |
| FIVE_MINUTE | 5 minutes |
| TEN_MINUTE | 10 minutes |
| FIFTEEN_MINUTE | 15 minutes |
| THIRTY_MINUTE | 30 minutes |
| ONE_HOUR | 1 hour |
| ONE_DAY | 1 day |

We plan to retrieve authorized 1-minute bars and optionally aggregate into 3m/5m/10m/15m/30m/1h, with correct session anchoring, missing-bar policy and verification against provider intervals. For 5m OHLCV: first open, maximum high, minimum low, last close, sum of interval volumes. Do not approximate true candles using occasional LTP snapshots.

## Provider interface and data flow
- Authentication/session manager: use documented current login/refresh flow, secure credentials, handle expiry and revoke; no secrets in repository.
- Instrument catalog: stable internal instrument ID and provider token/segment/series mapping; periodic authorized refresh.
- Historical client: bounded date-range queries, interval mapping, normalization, rate limit, retry with backoff and gap recovery.
- WebSocket client: authorized subscriptions, heartbeat, parsing/schema version, reconnect/resubscribe, stale status, gaps and quality.
- Storage: normalized OHLCV and revisions with timestamps, provider source, data permission scope, idempotent writes and validation.
- Events: final candle only after appropriate verification/reconciliation; partial bars used only with explicit label, not stable strategy input.

## WebSocket
Public SmartAPI documentation lists WebSocket v2 endpoint:
```text
wss://smartapisocket.angelone.in/smart-stream
```

The docs describe authenticated connection, subscribe/unsubscribe, heartbeat and binary market payloads. The conversation identified documented per-client limits of up to three concurrent connections and 1,000 token/mode subscriptions per session. Confirm the current limits and schema directly before implementation, including whether the desired universe is entitled and whether quotas differ by mode. Never attempt to bypass quotas. Do not expose feed tokens in browser URLs or logs.

WebSocket feed updates may not contain every exchange trade. Do not conflate quote, LTP, cumulative day volume, day high/low and true individual minute OHLCV. Confirm feed mode; reconcile local bars with provider historical final bars. Recover missing bars, deduplicate and classify late updates. Stop/flag stale evaluations.

## Findings from the official documentation
All 20 pages under https://smartapi.angelone.in/docs were read on 2026-12-29. **Nothing here has been tested against the API.** No login was made. Recheck before 1B.

### Size of the API
37 REST endpoints, 2 WebSocket feeds (live prices, order status) and 1 daily instrument file. Paper trading needs only login, tokens, logout, historical candles, live quotes, the instrument file and the price feed.

### Login
- `POST /rest/auth/angelbroking/user/v1/loginByPassword` with client code, PIN and TOTP returns `jwtToken`, `refreshToken` and `feedToken`. The session lasts until midnight, so login is needed every trading day.
- `POST /rest/auth/angelbroking/jwt/v1/generateTokens` exchanges the refresh token for new tokens.
- Requests carry `Authorization: Bearer`, `X-PrivateKey` (API key), `X-UserType: USER`, `X-SourceID: WEB`, `X-ClientLocalIP`, `X-ClientPublicIP` and `X-MACAddress`.
- `AG8001` invalid token, `AG8002` expired token, `AG8003` missing token, `AB8050`/`AB8051` invalid/expired refresh token.

### Rate limits (REST limits are per client code)

| Call | Per second | Per minute | Per hour |
|---|---|---|---|
| Historical candles | 2 | 40 | 2,000 |
| Live quote (up to 50 symbols) | 10, but its own page says 1 | 500 | 5,000 |
| Login | 1 | - | - |
| Token refresh | 1 | - | 1,000 |

Going over returns HTTP 403, not 429. Use 1 per second for quotes until tested.

### Historical candles
- Body: `exchange`, `symboltoken`, `interval`, `fromdate`, `todate` as `yyyy-MM-dd HH:mm`.
- Each row is `[timestamp with +05:30, open, high, low, close, volume]`. Prices are JSON numbers: parse them as decimals, never floats.
- Longest range per request, in days: 1m 30; 3m 60; 5m and 10m 100; 15m and 30m 200; 1h 400; 1d 2,000.
- **There is no revision number.** If a later answer differs, nothing in it says which is right. 1D must decide when a second reading counts as a correction.

### Live prices (WebSocket 2.0)
- 3 connections per client code, 1,000 token/mode subscriptions per connection, a text `ping` every 30 seconds.
- Binary, little-endian. Prices are integers in paise. Modes: LTP 51 bytes, Quote 123, Snap Quote 379.
- Volume is cumulative for the day. The feed sends snapshots, not every trade, so candles built from it stay provisional.

### Instrument file
One daily JSON file with `token`, `symbol`, `name`, `lotsize`, `tick_size`, `exch_seg` and `is_cas_enabled`. The sample tick size is `5.000000`, which appears to be paise. The page calls the file CSV but shows JSON.

### Closing auction changed normal trading hours
From 3 August 2026, eligible stocks stopped normal trading at 15:15. From 7 December 2026 it is 15:30 again, with the auction from 15:30 to 15:40. `is_cas_enabled` gives only today's eligibility, not its history. The August date came from news reports; confirm both against NSE circulars before building the real calendar.

### What this means for trading 09:30 to 14:00
- Log in before 09:15. Load earlier days first, collect from 09:15 and take no entries before 09:30.
- Confirming every stock every minute allows at most 33 stocks (2,000 per hour). Start with 20 to 30.
- Paper positions still open at 14:00 need a rule from the owner.

### Not settled by the documentation
- **Candle delay.** No figure is given. Forum users report from about 5 seconds to over a minute. Measure it in 1B; the importer currently waits 2 minutes.
- **Permission** to store the data, show it to other users or send it to an AI provider. Get this in writing before any use beyond private testing.
- Whether historical candles include auction trades after 15:30, and what is returned for a minute without trades.

## Required documentation for Phase 1
- [x] Authentication, session lifetime and headers.
- [x] Historical candle request, response, range and rate limits.
- [x] Instrument file location and sample.
- [x] WebSocket 2.0 protocol, modes and limits.
- [ ] Market data permission and allowed private development use.
- [ ] Recorded real responses, with secrets removed, to test against.
- [ ] The owner's small list of instruments for the first smoke test.

## Phase 1 acceptance checklist
- Offline synthetic market data and adapter mock tests run without credentials.
- Authorized session smoke test only when explicit permission/keys are configured securely.
- Instrument mapping and normalized history verified with fixtures.
- Candle response sorted and validated; gaps, duplicate and revision behavior tested.
- Throttling, reconnect, stale feed, token expiry and provider failure tested.
- No real order endpoints. Market data stays auditable and source-scoped.

## Future broker integration (not MVP)
Angel One may be an execution adapter later. Need current login/auth and order/modify/cancel, fill, position, funds/margin, order event and errors docs, user-level broker authorization and compliance review. Its current notice requires registered static IP for API order execution effective 1 April 2026. Verify at future implementation; do not use any order credentials now.

## References
- Historical API (official): https://smartapi.angelone.in/docs/Historical
- Live quote API (official): https://smartapi.angelone.in/docs/MarketData
- WebSocket 2.0 (official): https://smartapi.angelone.in/docs/WebSocket2
- Rate limits (official): https://smartapi.angelone.in/docs/RateLimit
- Closing auction session (official): https://smartapi.angelone.in/docs/CASDoc
- Exchange regulation/static IP notice: https://smartapi.angelone.in/exchange-regulations
- General SmartAPI product info: https://www.angelone.in/knowledge-center/smartapi/detailed-introduction-to-smartapi

Recheck the current official docs and owner-supplied details before each integration. Endpoint access and pricing claims do not establish commercial data-use permission.

# Angel One SmartAPI — Market Data Integration

## Purpose and boundary
Angel One is the proposed provider for accurate historical intraday OHLCV and authorized market data during private development/testing. It is not the paper broker. No real order APIs or credentials required for paper MVP. Do not assume personal account data can be displayed/redistributed to SaaS customers or used for public simulation; verify permitted collection, retention, display, AI processing and usage first.

## Facts supplied by the owner
Historical API provides candles for stocks, indices and other instruments using the exchange parameter. Both endpoints below were supplied in the discussion and also appear in Angel One docs; verify current API contract before implementing.

| Network | Historical candle endpoint |
|---|---|
| IPv4 only | https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData |
| IPv4/IPv6 | https://apiconnect-v2.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData |

Method: POST. Exact request/response, auth headers, rate limits, date formatting and token lifecycle not supplied in full yet.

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

## Required documentation for Phase 1 (owner to provide before API coding)
- [ ] Current SmartAPI authentication and session generation, refresh/expiry and required headers (redacted).
- [ ] Complete historical candle API sample request and raw response; exact timestamp/timezone, volume and error semantics.
- [ ] Maximum days per interval/date-query and API rate limits, quotas and retry rules.
- [ ] Instrument master endpoint/sample JSON, mapping fields, segment/series, precision and token updates.
- [ ] WebSocket v2 authentication, subscribe/unsubscribe request examples, mode/payload schema (binary definitions), heartbeat, reconnect and quotas.
- [ ] Market-data permissions / account entitlement and allowed private development use.
- [ ] Sample authorized small instrument set and test windows; no real credentials included.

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
- Historical API documentation (official): https://smartapi.angelone.in/docs/Edis/
- WebSocket market data (official): https://smartapi.angelone.in/docs/MarketData
- Exchange regulation/static IP notice: https://smartapi.angelone.in/exchange-regulations
- General SmartAPI product info: https://www.angelone.in/knowledge-center/smartapi/detailed-introduction-to-smartapi

Recheck the current official docs and owner-supplied details before each integration. Endpoint access and pricing claims do not establish commercial data-use permission.

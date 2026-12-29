# NSE MCP — Market Research Integration

## Scope and data rights
Use these two official remote MCP servers as a separate informational/research module. They are not live trade feeds, historical intraday candle services, or broker order APIs. No LLM is required for direct tool calls; the backend can use the Python MCP client. The public NSE MCP page describes access without an API key and delayed intraday data; verify present terms and capabilities. The user's captured tool schemas report some per-tool refresh intervals. A refresh interval is not proof of execution-quality real-time data.

NSE restricts MCP to informational use and does not grant commercial exploitation, redistribution or model training/fine-tuning rights. Do not call it from the strategy/risk/execution pipeline or expose its data to SaaS customers without explicit rights. AI tool access requires permission to send source data to that model provider. Use source labels, as-of dates, freshness, warnings and data-purpose checks.

| Server | URL | Captured tools |
|---|---|---:|
| CM Market | https://mcp.nseindia.in/cmmkt/mcp | 18 |
| Bhavcopy | https://mcp.nseindia.in/bhavcopy/cm/mcp | 25 |

The lists below are based on the exact schemas uploaded by the owner during the December 2026 conversation: Pasted text (2).txt (CM Market) and Pasted text(5).txt (Bhavcopy). These are captured schema listings, not live verification. Discover current schemas and validate them when implementation starts. Parameter names are case-sensitive; all listed inputs were marked required in the respective captured schemas (even where descriptions mention defaults or omission).

## How MCP works
A normal MCP client discovers tools via tools/list, then performs tools/call over remote HTTP. The LLM, if present, selects a name and arguments; the client performs the protocol request. One endpoint per server, not a different REST URL per tool. SDK handles protocol version, session/headers and transport. Example conceptual request (client-managed protocol metadata omitted):

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {"name": "cm_get_stock_quote", "arguments": {"symbol": "RELIANCE"}}
}
```

Tool definitions indicate periodic data refresh and caches (including last-crawled metadata), but the exact upstream REST/WebSocket source is not publicly established. Do not infer a private API or scrape website endpoints. We chose MCP directly after exploring other website APIs.

## Testing without an AI model
Use MCP Inspector with a compatible Node.js version. In private authorized research/testing:

```bash
npx @modelcontextprotocol/inspector --cli https://mcp.nseindia.in/cmmkt/mcp --transport http --method tools/list
npx @modelcontextprotocol/inspector --cli https://mcp.nseindia.in/bhavcopy/cm/mcp --transport http --method tools/list
```

Open UI using npx @modelcontextprotocol/inspector, choose Streamable HTTP, connect, list tools, select permitted read-only tool, fill displayed schema and inspect raw result. Do not call maintenance/mutating tools.

Sample permitted read-only request for history in a test environment:

```json
{"name":"get_stock_history","arguments":{"symbol":"RELIANCE","months":1,"endDate":"today"}}
```

The owner supplied tool schemas, not actual response records. Do not invent result wrapper fields; capture samples. Support MCP structured/text results, error flags, warnings and response shape changes.

## CM Market — 18 tools

| # | Tool | Input parameters (type) | Purpose |
|---:|---|---|---|
| 1 | `cm_get_live_market_data` | `index` (string) | Gainers or losers by variation; valid values: gainers, loosers (exact spelling); 5-minute refresh described. |
| 2 | `cm_get_equity_stocks` | `limit` (integer), `symbolFilter` (string) | Equity snapshots with LTP, day OHLC, change, volume and 52w range; prefix filter; default 100/max 500; 1-minute refresh described. |
| 3 | `nse_get_losers` | `limit` (integer) | Top N losers sorted by % loss; 0 uses default; max 50. |
| 4 | `cm_get_call_auction_stocks` | `limit` (integer), `symbolFilter` (string) | Latest call auction stocks (CA/CB) with price/volume; prefix filter; 1-minute refresh described. |
| 5 | `cm_get_bond_stocks` | `limit` (integer), `symbolFilter` (string) | Bond/debt snapshots and previous close; filter and limit; 1-minute refresh described. |
| 6 | `cm_get_live_gainers` | None | Raw gainers grouped by index; not sorted for top-gainers queries. |
| 7 | `nse_get_gainers` | `limit` (integer) | Top N sorted gainers, 0 uses default; max 50. |
| 8 | `cm_get_data_status` | None | Freshness of gainers/losers cached data. |
| 9 | `cm_get_stock_quote` | `symbol` (string) | Single exact-symbol snapshot with LTP, day open/high/low, change, volume, 52w range, series and latestTimestamp. |
| 10 | `cm_get_closing_bell` | None | Computed closing market brief (benchmark, sectors, movers, breadth and related data). |
| 11 | `cm_get_index_quote` | `indexName` (string) | Full quote for one named index; day OHLC, changes and ranges. |
| 12 | `cm_get_open_bell` | None | Computed opening market brief. |
| 13 | `cm_get_sme_stocks` | `limit` (integer), `symbolFilter` (string) | SME stock snapshots with prefix filter and limit. |
| 14 | `cm_get_market_wrap` | None | Computed overall market summary. |
| 15 | `cm_get_live_losers` | None | Raw losers grouped by index; not sorted for top-losers queries. |
| 16 | `cm_get_live_indices` | `group` (string), `nameFilter` (string) | Latest index values and day OHLC; filter by group/name. |
| 17 | `nse_get_market_movers` | `indexName` (string), `limit` (integer) | Primary sorted top gainers/losers rankings by index and limit. |
| 18 | `cm_get_allstocks_status` | None | All-stocks cache freshness and segment counts. |

## Bhavcopy — 25 tools

| # | Tool | Input parameters (type) | Purpose |
|---:|---|---|---|
| 1 | `get_top_by_volume` | `date` (string), `n` (integer), `sortBy` (string) | Most actively traded on a date by volume or turnover (value). |
| 2 | `get_top_movers` | `date` (string), `n` (integer), `direction` (string) | Top gain/loss by date; raw prices, check corporate actions for false large losses. |
| 3 | `nse_lookup_symbol` | `query` (string) | Partial symbol/name lookup; returns tickers only. |
| 4 | `get_market_mood` | `date` (string) | Factual market breadth, India VIX and benchmark context, not a prediction. |
| 5 | `force_gc` | None | Maintenance/memory cleanup; non-read-only. NEVER invoke from the platform. |
| 6 | `get_index_valuation` | `indexName` (string), `months` (integer), `date` (string) | Index P/E, P/B and yield, with recent range/percentiles. |
| 7 | `get_market_breadth` | `date` (string) | Advancers, decliners and related market-wide breadth. |
| 8 | `get_corporate_actions` | `symbol` (string), `fromDate` (string), `toDate` (string) | Split, bonus, dividend and other events with ex-dates; errors/warnings matter. |
| 9 | `get_index_movers` | `date` (string), `period` (string), `n` (integer), `scope` (string) | Top gaining/losing indices by date, period and scope. |
| 10 | `compare_indices` | `indexNames` (array of string), `months` (integer), `date` (string) | Compare index performance, risk and valuation across a period. |
| 11 | `get_ltp_by_date` | `symbol` (string), `date` (string) | Closing price for symbol/date; previous available trading day on non-trading days. |
| 12 | `get_bulk_quote` | `symbols` (array of string) | Latest available daily snapshots for up to 50 symbols, not guaranteed real-time quotes. |
| 13 | `get_volume_analysis` | `symbol` (string), `days` (integer) | Historical volume trends and spikes over N days. |
| 14 | `get_stock_history` | `symbol` (string), `months` (integer), `endDate` (string) | Daily raw OHLCV, up to 3 months per call; page via next_end_date. |
| 15 | `get_index_snapshot` | `date` (string), `filter` (string) | End-of-day index snapshot, OHLC and valuations. |
| 16 | `get_volatility` | `symbol` (string), `days` (integer) | Historical stock volatility over N trading days. |
| 17 | `get_price_performance` | `symbol` (string) | Stock performance over fixed historical horizons. |
| 18 | `search_symbols` | `query` (string) | Search by company name or symbol with prices if available. |
| 19 | `get_stock_vs_index` | `symbol` (string), `indexName` (string), `months` (integer), `date` (string) | Compare stock vs benchmark: returns, outperformance, beta/correlation. |
| 20 | `compare_stocks` | `symbols` (array of string), `months` (integer) | Compare multiple equities over a historical period. |
| 21 | `get_index_history` | `indexName` (string), `months` (integer), `endDate` (string) | Daily index history, OHLC, turnover and valuation fields. |
| 22 | `get_cache_status` | None | Historical Bhavcopy cache status, counts, range and estimated heap. |
| 23 | `moving_average` | `symbol` (string), `days` (integer) | Simple moving average of past closes. |
| 24 | `get_52_week_high_low` | `symbol` (string) | 52-week high/low and related current position. |
| 25 | `get_index_performance` | `indexName` (string), `date` (string) | Index return horizons and 52-week ranges. |

## Initial integration scope (Phase 2)
Expose only an approved, read-only subset initially: market movers, market breadth, market mood, index snapshot/performance, stock history and corporate actions, symbol search, stock comparison, cache status. Select permitted tools according to user intent; no financial recommendations or execution. Do not expose arbitrary tool names or allow force_gc.

- cm_get_equity_stocks uses limit (integer) and symbolFilter (string), both required. Empty prefix means all equity stocks within limit; do not scrape or exhaust limits.
- cm_get_stock_quote uses exact symbol. Day open/high/low are not 1-minute candles.
- get_stock_history uses symbol, months and endDate. Captured schema requires all. Use at most 3 months per call; next_end_date returned from a previous result for older chunks. Exact pagination/result wrapper needs verification.
- Historical data is raw/unadjusted for splits/bonuses. Use permitted get_corporate_actions with exact symbol, fromDate, toDate and check warnings/errors; missing/failed corporate action lookup is not confirmation of none.
- get_bulk_quote is a historical server snapshot, not an intraday execution feed.
- Display timestamps and data freshness. Check cm_get_data_status, cm_get_allstocks_status, get_cache_status when appropriate. Do not call expensive status endpoints per tick.

## Backend responsibilities
- Two endpoint configurations, isolated MCP sessions through SDK, schema discovery and version/contract fixture tests.
- Allowlist, typed arguments, request/response limits, rate-limit compliance, timeout/backoff, no retries on invalid input.
- Normalized research envelope with tool/endpoint, requested arguments, as-of/source, warnings, original result only where storage rights allow, error and freshness.
- Tenant access and source-entitlement gate; no general-purpose relay, no order path, no automation pipeline consumption, no unrestricted AI tool access.
- User-facing read-only research UI, not actionable investment advice. Research data retention and sharing subject to terms.

## Owner documentation needed for Phase 2
- [x] Schema discovery output for CM Market and Bhavcopy (43 names summarized above).
- [ ] Actual response fixtures: quote, equity snapshots, history, bulk quote, movers, market breadth, corporate actions, index snapshots and freshness/status; redact secrets.
- [ ] Current terms/permissions and allowed API usage/rate behavior; no assumption of public SaaS rights.
- [ ] UI design preference and approved subset of tools.
- [ ] Clarify raw vs structured content, dates, currency, volume, corporate-action warnings and errors.

## References
- Official NSE MCP description and access terms: https://www.nseindia.in/nse-mcp
- NSE website terms: https://www.nseindia.in/static/nse-terms-of-use
- MCP Inspector documentation: https://modelcontextprotocol.io/docs/2026-07-28/tools/inspector
- MCP transport documentation: https://modelcontextprotocol.io/specification/2025-06-18/basic/transports (version reference; check current supported protocol when coding)

No verified upstream data endpoint is asserted. No response values fabricated. The tool schemas are a point-in-time owner supplied snapshot.

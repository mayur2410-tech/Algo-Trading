# Development Roadmap — Phase-by-Phase Build Plan

## How to use this roadmap
Every phase is an independently testable milestone. Do not implement the next phase until the owner approves the current phase after reviewing the tests and behavior. Mark each phase as NOT STARTED, IN PROGRESS, BLOCKED or VERIFIED with evidence. Current status: **Phase 0 VERIFIED and accepted by the owner (2026-12-29); Phase 1 IN PROGRESS (1A, 1B and 1C accepted; 1C on synthetic data only; 1B without candles); Phases 2–11 NOT STARTED.**

Start with a private, paper-only environment and synthetic fixtures. Confirm permissions for any real market data used in private development. Public SaaS and live broker orders require separate release approvals. All date/time examples are IST unless specified; store UTC internally.

## Milestone summary

| Phase | Module | Depends on | Exit result |
|---|---|---|---|
| 0 | Foundation | Owner confirmation | Authenticated tenant-scoped application shell |
| 1 | Market Data Engine | 0 + authorized provider docs | Normalized historical/live data with tested recovery |
| 2 | Market Watch + NSE MCP Research | 1 + MCP samples | Usable charts and isolated read-only research |
| 3 | Indicators | 1 | Correct deterministic indicator library |
| 4 | Rule evaluator + Scanner | 1, 3 | Configurable scans returning reasoned matches |
| 5 | Strategy Builder + evaluator | 4 | Versioned validated strategies and signals |
| 6 | Risk + Paper Broker + Portfolio | 5 | Simulated orders, fills, balances and positions |
| 7 | Backtesting | 6 | Reproducible replay and analytics |
| 8 | Automated deployment runtime | 7 | Continuous paper strategy lifecycle and recovery |
| 9 | AI assistant | 5, 7, 8 | Validated draft and read-only explanations |
| 10 | Production SaaS readiness | 8, applicable 9, legal/data approval | Secure approved public release, if permitted |
| 11 | Live broker adapters | 10 + separate broker/regulatory approval | Authorized controlled execution release |

## Phase 0 — Project foundation

**Goal:** build just the scaffolding and secure base; no data integrations or trading engine.

### Tasks
1. Inspect repo, branches, existing app and conventions; create feature branch only if owner requests. Agree on app name, initial scope and stack.
2. Initialize FastAPI and React/Vite/TypeScript with environment settings, linting, typing and test runners. Create Docker Compose for API, frontend, PostgreSQL, Redis.
3. Add migrations, database health/readiness, structured exception handling and request IDs. Keep .env.example without credentials.
4. Implement identity/session authentication, secure password handling if using password auth, logout and authorization. Define tenant membership and default personal tenant.
5. Add tenant-aware repositories and API dependencies. Secure cookies/CORS/CSRF as applicable. Validate tenant context server-side.
6. Create responsive original shell, navigation, settings and error/loading states. Only working sections active; future sections explicitly disabled.
7. Implement minimal authenticated dashboard shell, health and development fixtures. No misleading market values.

### Acceptance
- Document fresh setup commands, local Docker run and migration.
- Auth/session tests pass; invalid login, expiry and logout handled.
- Tenant A cannot access tenant B records via IDs, list queries or manipulated payloads.
- Backend tests and frontend production build pass.
- No broker credentials, order APIs or external data dependencies.
- Phase 0 demo runs from a clean checkout.

**Verification evidence (2026-12-29):** backend tests on real PostgreSQL and Redis (`backend/tests`), frontend tests and production build, and a run from a fresh clone with empty databases. Commands are in [SETUP.md](SETUP.md). Registration was added at the owner's request.

**Owner input:** confirm technology stack, authentication preference, product name, repository/root and any design preferences. No Angel One secrets yet.

## Phase 1 — Market Data Engine

**Goal:** trustworthy candle and snapshot data. See integrations/ANGEL_ONE.md.

Each subphase needs its own owner approval.

| Subphase | Scope | Status |
|---|---|---|
| 1A | Provider abstraction, normalized candles, synthetic provider | VERIFIED and accepted by the owner (2026-12-29); see [MARKET_DATA.md](MARKET_DATA.md) |
| 1B | Angel One authentication and instrument master | VERIFIED live and accepted by the owner (2026-12-29); calendar review open. Refresh and error cases tested with made-up responses only. See [details](integrations/ANGEL_ONE.md#login-and-stock-list-phase-1b) |
| 1C | Historical candle API, storage and timeframe aggregation | VERIFIED on synthetic data only and accepted by the owner (2026-12-29); see [MARKET_DATA.md](MARKET_DATA.md). Real provider data and the 5-minute comparison need 1B |
| 1D | Live WebSocket, candle reconciliation and recovery | NOT STARTED, needs 1B |

### 1A. Provider contract and fixtures
- Define provider interface for session, instruments, historical candles, subscriptions and health.
- Implement synthetic provider and deterministic fixtures first; support offline tests without API rate constraints.
- Model normalized candles/snapshots, source, timestamps, market session, validation errors and data quality.
- Define the market session model (hours, holidays, special sessions) that candles are validated against.

### 1B. Angel One session and instrument mapping
- Use the verified authentication/session documentation. Secure credentials and tokens; never log secrets.
- Implement session lifecycle, errors, rate throttling and bounded retries; no auth bypass.
- Sync instrument master, validate unique IDs/mappings, handle changing symbols/tokens/series and map exchange/instrument IDs; save last refresh.
- Support a small authorized watchlist first.

### 1C. Historical candles
- Define storage/indexes, idempotent upsert and query ranges.
- Retrieve 1-minute OHLCV, initial small date range, validate actual input/output contract.
- Chunk date windows to provider limits; respect quotas; distinguish no trades, missing data, invalid instrument and API failure.
- Persist source/quality metadata, return ordered paginated results; detect gaps; support idempotent repeat backfill.
- Aggregate higher timeframes from verified 1-minute data respecting market session/time boundaries and actual interval volume. Compare sampled 5-minute aggregates to official 5-minute data if authorized.
- Implement admin/development ingestion controls and backfill progress.
- Add authenticated API to retrieve candle data and metadata.

### 1D. Live data and final candles
- Implement authorized WebSocket subscription management, parsing, heartbeat, reconnect backoff, stale-feed indicators and resubscribe.
- Separate latest snapshots from true candle records. Do not infer true intrabar highs/lows/volume from sparse snapshots. Treat locally built candles as provisional until reconciled.
- Backfill/reconcile gaps with official historical data under limits. Publish finalized-candle events, recording revisions/corrections.
- Market calendar/session logic and time-zone tests. Capture timestamps consistently.
- Add ingest worker monitoring (last message, last finalized candle, rate usage, gaps).

### Acceptance
- Offline synthetic mode works and produces known candles.
- Provider integration tests use mocks/fixtures; authorized small-scope smoke test if permission and credentials available.
- Repeated ingestion does not duplicate records, corrupt volume, or overwrite newer verified data with old revisions.
- OHLC invariants, session anchoring and aggregation tested.
- Disconnect, reconnect, token expiry, rate limit, error and missing-data behavior tested.
- Candle API returns timestamps/quality/source; no order routing exists.

**Owner docs needed at start:** current Angel One login/token/auth headers and errors; instrument master schema and example; complete historical API body and response; interval, date range and rate-limit constraints; WebSocket v2 authentication, subscriptions, binary/message schemas, volume semantics and limits; permitted private usage/data entitlements. User already supplied historical endpoint and interval list; other details remain to be supplied. Use private environment variables, not chat, for secrets.

## Phase 2 — Market Watch and NSE MCP Research

**Goal:** useful visual market interface, with research separated from execution.

### Tasks
- Implement instrument search, watchlist CRUD, candle charts, timeframe/date selector and loading/empty/error/freshness states.
- Use Lightweight Charts with original layout, exchange time formatting and source labels. Load series incrementally.
- Show open/high/low/close/volume, distinguish current snapshot vs finalized bar.
- Build MCP client wrappers for CM Market/Bhavcopy; discover or verify tool schemas, validate arguments, parse structured or text content, handle errors/timeouts.
- Implement read-only research endpoints/UI: market movers, market breadth/mood, company history, comparisons, indices, corporate actions and volume analysis. Show as-of timestamps and unadjusted historical warnings.
- Use tool allowlist and explicit permission; never call maintenance/mutating tools. Do not connect NSE MCP data to scanner, indicators, strategy events, risk or order execution.
- Enforce source restrictions; private authorized informational use only. No public distribution until cleared.

### Acceptance
- Search/watchlist/charts work from synthetic or authorized data; chart displays accurate timeframe and freshness.
- Both MCP servers represented by independently testable adapter fixtures; live smoke test only if permitted.
- Error/warning/as-of metadata is preserved.
- Research routes cannot emit trading events and only approved tools callable.
- UI does not present old data as live/tick feeds.

**Owner docs:** existing uploaded MCP schemas are summarized in integrations/NSE_MCP.md (43 tools). Provide representative raw tool responses for quote, equities, market movers, history, market breadth, corporate actions and status when needed; current terms/permissions; preferred UI references. Do not supply undocumented APIs as primary integration.

## Phase 3 — Indicator Engine

**Goal:** reusable, deterministic calculations for scanners, strategies and chart overlays.

### Tasks
- Build registry specifying name, parameters, input series, minimum lookback, warm-up and output type.
- MVP: SMA, EMA, RSI, MACD, ATR, Bollinger Bands, VWAP, volume SMA, previous closed-bar properties and crossings; additional indicators (WMA, Supertrend, ADX, OBV, stochastic) after initial correctness.
- Implement batch historical and incremental calculations with consistent results. Handle gaps/undefined and warm-up; no NaN-to-zero conversion for trading.
- Cache by instrument, timeframe, normalized parameters, source and candle/version identity. Compute shared dependencies once.
- Add indicator API/chart overlays only after calculation tests.
- Test known fixtures and verify reference formula/seeding definitions. VWAP must respect session and its approximation limitations if computed from bars.

### Acceptance
- Known calculations validated against trusted fixtures/tolerance.
- Batch and incremental outputs agree with same input and algorithm version.
- Missing bars and insufficient lookback produce UNKNOWN/unavailable results, not false opportunities.
- No look-ahead and no LLM in calculation.

**Owner input:** priority indicator list, formula/parameter choices and trusted reference data or expected sample calculations. No external paid indicator service required.

## Phase 4 — Shared Rule Evaluator and Stock Scanner

**Goal:** reusable rule tree and scanner that finds matching stocks without trading.

### Tasks
- Build typed JSON condition model: comparisons, price/indicator operands, crossovers, AND/OR groups. Use allowlisted operators and structured values.
- Validate parameter bounds, supported timeframe, type, depth and dependencies. Never run arbitrary eval, exec or supplied code.
- Three-valued result (TRUE/FALSE/UNKNOWN) with diagnostics; define group/cross semantics.
- Universe selection: explicit watchlists first, then authorized Nifty universes using correct membership snapshot for historical tests.
- Saved scanners, manual evaluation on latest finalized candle, optional scheduled/continuous scan when runtime exists, result timestamps and match reason.
- Efficient batch evaluation; only relevant symbols/indicator combinations.
- Frontend no-code condition builder, validation and results. No direct order submission.

### Acceptance
- Nested rule fixtures pass including crossing edge cases, missing data, warm-up, true/false/unknown and invalid schemas.
- Same configuration on same input returns same matches.
- Scanner result is tenant scoped and contains as-of and explanation.
- No trading or payment effects.

**Owner input:** 2–3 scan examples and exact operators needed. Approve watchlist/universe behavior and a reference UI if desired.

## Phase 5 — Strategy Engine and Builder

**Goal:** create reusable strategies and evaluate signals, not submit orders yet. See STRATEGY_ENGINE.md.

### Tasks
1. Define validated strategy schema and dependencies: universe, timeframe, entry/exit rule trees, position sizing, session, re-entry and cooldown, risk policy reference, execution settings.
2. Store strategy drafts and immutable versions. Editing a deployed strategy creates a new version rather than silently changing active intent.
3. Build deterministic evaluator with explicit position context. Evaluate on closed-candle events; exit priority over entry; flat/entry pending/open/exit pending state, no duplicate entries.
4. Produce signal records including source event, rule outcome, strategy version, instrument, reason, data timestamps and deduplication key. Signal is not a fill.
5. Establish deployment contract and parameter overrides; running deployment orchestration arrives in Phase 8.
6. Build no-code strategy editor: entry/exit conditions, universe/timeframes, required parameters, validation, summary and saved versions.
7. Test sample user-authored strategies on fixtures (both positive and negative cases).

### Acceptance
- Save, validate, edit, version, clone and review strategies without arbitrary code.
- Demonstrable signals with deterministic explanations based on known candles.
- Duplicate event and out-of-order handling cannot create duplicate intent.
- UNKNOWN or stale inputs block new entries.
- No actual or paper trade submitted directly by evaluator; execution behind later risk/broker boundaries.

**Owner docs at start:** two or three exact user-designed strategies; entry/exit conditions, indicator parameters, timeframes, universe, sizing, session cutoff, re-entry, cooldown, exit priority and behavior during gaps. Architecture will not assume particular strategies are profitable. Any user-contributed rule is test input.

## Phase 6 — Risk Management, Paper Broker and Portfolio

**Goal:** implement financially consistent simulation, not live orders. See PAPER_BROKER_BACKTEST.md.

### Tasks
- Define risk policy, account- and deployment-level limits, available funds, exposure, positions, session and data freshness checks.
- Atomic reservation/release for paper funds; unique order intent key. Coordinate concurrent signals from different strategies on same account.
- Implement paper account with configurable virtual capital and audit trail. Simulated brokerage/fees/slippage and position accounting.
- Paper broker adapter and market/limit orders first; add stop and stop-limit after trigger/fill semantics approved. Do not use real broker as paper executor.
- Implement pending, filled, partially filled, cancelled, rejected and expired transitions with event log. Manage remaining quantity and reserved funds.
- Fill using next eligible price/candle; conservative candle-only path ambiguity handling. Explicit execution model and assumptions.
- Portfolio ledger, balance, positions, average cost, realized/unrealized P&L, charges, trades, equity. Position projections reconcile ledger/fills.
- User-visible controls: paper account, order/trade book, positions, risk settings, cancel pending, explicit simulated close, audited reset.
- Bind strategy intents to risk approval and paper execution in tests. No live adapter or live credentials.

### Acceptance
- Balance and position invariants verified with deterministic fixture orders; fees and negative/unavailable balances handled.
- Duplicate order requests/worker retry do not duplicate fills.
- Competing requests cannot overspend same funds.
- Reject stale data, unsupported orders and risk limit violations with reasons.
- Partial fill/cancel/restart preserve account totals.
- All simulated data/actions labeled PAPER.

**Owner docs:** virtual starting capital; long-only/short eligibility; fee schedule/assumptions; fill/slippage approach; order types; order expiry and square-off; risk rules and reset behavior. Confirm MVP scope before expanding beyond equities.

## Phase 7 — Backtesting Engine

**Goal:** use same rule/indicator/risk/simulated broker logic with historical event replay.

### Tasks
- Implement backtest job configuration: immutable strategy version, input dataset/source/revision, universe as of date, parameters, date range, starting capital, fees/slippage, execution and risk model.
- Historical loader/replay clock sorted by time, including warm-up before start, missing-data policy and session boundaries.
- Prevent future leakage: indicators have only data available at decision timestamp; signal at close cannot fill at already-observed favorable price.
- Isolated simulation account per run (no mutation of forward paper/live account).
- Corporate action policies: raw versus adjusted series, split/dividend handling and explicit warning. Reject unsupported corporate-action scenarios if correctness cannot be ensured.
- Record signals, rejected intents, orders, fills, trades, account equity and metrics.
- Asynchronous bounded job queue with progress, cancellation and failure handling.
- UI config form, run history, equity/drawdown chart, trade table, assumptions and report export.
- Metrics: gross/net P&L, return, max drawdown (definition), win rate, profit factor (handle no losses), total trades, fees, exposure, optional benchmark where authorized; test calculation edge cases.
- Separate in-sample and out-of-sample windows; avoid survivorship/look-ahead bias and clearly disclose data limitations.

### Acceptance
- Same code/data/config/version produces repeatable report.
- Expected fixture trade list and P&L match manually calculated values.
- Future candles unavailable during decisions; gap, fee and ambiguous fill cases tested.
- Backtest cannot affect active paper account.
- Results display assumptions and uncertainty; no promises of future returns.

**Owner input:** time ranges/data rights, example strategies, preferred metrics, commission/slippage parameters, universe and corporate action policy.

## Phase 8 — Continuous Automated Paper Deployments

**Goal:** complete the first end-to-end functional private algo trading MVP.

### Tasks
- Build deployment start/pause/resume/stop lifecycle bound to immutable strategy version, parameter set, paper account, universe and risk config.
- On start validate dependencies, initial lookback, sessions, data availability, permissions and risk config.
- Worker pipeline consumes finalized market events; indicator cache resolves dependencies; evaluates eligible strategies; persists signals; risk check; paper broker; portfolio updates.
- Use at-least-once-safe event delivery, stable deduplication keys, durable checkpoints, recovery and per-account concurrency controls.
- Handle event ordering, late corrections without blindly re-executing past signals, missed events, worker crashes, queue lag and stale data.
- End-of-session schedule/trading calendar, stop and pause semantics: pause new entries while maintaining approved exits; stop behavior explicitly selected (cancel, monitor existing, or simulated close). Do not abandon positions.
- Provide live UI updates, worker heartbeat, deployment/strategy status and event log with reasons.
- Build emergency paper kill switch, safe re-enable and reset policies.
- Test scale gradually with synthetic market events and authorized small universe; monitor resource use and missed events.

### Acceptance
- Deploy multiple independent strategies; matching candles trigger simulated buy/exit automatically with no browser open.
- Repeated event, restart and race do not duplicate order/fill or overspend funds.
- Paused/disabled strategy cannot generate unapproved entries; existing positions handled according to configured rule.
- Stale data and market closure block new entries.
- Paper and backtest shared core logic demonstrated.
- No live order submission code exists.

**Owner input:** deployment rules, start/stop semantics, trading session schedule, desired watchlists, number of concurrent strategies and private market-data authorization.

## Phase 9 — AI Copilot

**Goal:** AI-assisted workflow, never real or simulated order authority. See AI_INTEGRATION.md.

### Tasks
- Define provider abstraction, server-side API credential, token/cost budgets and request audit.
- Implement natural-language strategy draft using constrained structured JSON schema; validate and show missing fields before user confirmation.
- Provide read-only tools for tenant-owned backtest, strategy definitions, logs, portfolio and deployment status.
- Add explanation of no signals, rejection reasons and metrics using traceable facts.
- Optional research Q&A only with source-specific permission for external LLM processing; restrict NSE MCP data and no data training/fine-tune.
- Guard against prompt injection from tool output and untrusted strategy text. Tool authorization and tenant checks enforced outside model.
- Frontend chat/draft review, streaming if useful, source and assumption display.

### Acceptance
- Malformed/hallucinated strategy JSON rejected; no automatic deploy or execution.
- AI cannot access another tenant, secrets, orders API or data outside permission.
- Explanation cites underlying run/log and doesn't fabricate metrics.
- Cost limits and provider failures handled; deterministic system works without AI.

**Owner docs:** approved LLM/provider API docs, price/usage budget, data retention and processing permissions, authorized AI tool list and UX priority.

## Phase 10 — Production SaaS Readiness and Release Gate

**Goal:** prepare scalable, secure product only if operating model/data rights approved.

### Tasks
- Validate tenant isolation across API, workers, caches, DB, reports, exports, notifications and AI; quotas per tenant/deployment/backtest.
- Logging redaction, TLS, secure secrets, backup/restore, migrations, monitoring and incident procedures.
- CI/CD, dependency/vulnerability scanning, tests, rollout/rollback, production sizing and load tests.
- Data rights/entitlements, tenant-specific access, source/license tagging, retention/deletion and audit.
- Review Indian rules for public simulated trading, market data sharing/use, educational delay, algo provider responsibilities, research/advice features, AI processing and broker contracts with qualified counsel/providers. Document actual approvals.
- Define billing only when product scope is permitted. No unapproved strategy marketplace or rankings promising profits.
- Make UI disclaimers faithful: simulation, delay, source, no guarantee, no live orders.
- Enable public deployment only after written approval of permitted data and operating model.

### Acceptance
- Full test suite, load and recovery tests documented.
- Isolation attacks fail; no credential leaks; audit trail complete.
- All necessary data-use rights and regulatory/broker compliance decisions documented before customer access.
- Formal owner go/no-go.

**Owner docs:** written market data permissions, proposed customer/billing model, legal assessment, deployment environment, privacy and retention requirements.

## Phase 11 — Future Live Broker Integration (explicitly deferred)

**Goal:** controlled adapter-based real broker connection, only after separate approval.

- Reconfirm applicable SEBI/NSE/exchange and broker requirements, including empanelment/registration and rules for automated clients; do not assume a paper trading SaaS can simply enable live.
- Design user-linked broker account auth/token renewal using approved flows, encrypted credential references, account ownership checks and registered static IP where applicable.
- Implement broker-specific place/modify/cancel, status, trade events, positions, funds/margin, error/rate limits and session handling.
- Maintain separate live infrastructure, account data, endpoints, credentials, permissions and deployment approvals; no accidental PAPER -> LIVE conversion.
- Broker reconciliation: order request vs acknowledgement vs actual execution; timeout/status unknown; partial fills/rejections; never blind retry after ambiguous response.
- Introduce real mode-specific risk controls, emergency controls, source data quality, audit, operational controls and separate user authorization.
- Test in provider sandbox where possible (not assumed full market matching), then follow authorized rollout plan.

**Owner docs:** supported broker auth, complete order/fill/position/fund/margin contracts and streaming docs; rate limits; order and instrument rules; static IP requirements; broker contracts and regulatory approvals. Angel One static-IP notice: https://smartapi.angelone.in/exchange-regulations.

## Phase handoff template

Before work:
- Approved phase/subtask:
- Existing repo state:
- Sources and docs supplied:
- Missing input / assumptions:
- Scope explicitly out of phase:
- Proposed implementation and tests:

After work:
- Changes and user-visible behavior:
- Commands executed and results:
- Known limitations / failures:
- Completion criteria verified:
- Remaining blockers:
- Next phase documentation required:

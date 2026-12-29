# Project Context and Product Requirements

**Planning baseline:** 29 December 2026 (IST)  
**Status:** Architecture and roadmap approved for planning; implementation not started or verified by this handoff.  
**Purpose:** Transfer the substance of the design discussion into a repository-ready source of truth for Claude Code.

## 1. Product vision

Build an original web platform where a user defines a rules-based trading strategy, selects the stocks and timeframes to monitor, backtests historical data, deploys a simulation, observes decisions and paper positions, and measures performance. The desired experience is server-side automatic monitoring: once deployed, a strategy checks incoming market events and generates simulated entries/exits when its conditions are met, subject to risk controls. A browser does not need to stay open.

The platform should evolve into a commercial multi-user SaaS only after the applicable data rights and regulatory conditions are confirmed. Later, users may connect their own authorized brokers for live execution, but that is **not** part of the initial implementation.

## 2. Decisions from the conversation

| Subject | Decision |
|---|---|
| Initial market | NSE cash equities; initially long-only intraday simulation; expand to positional trades and other instruments deliberately later. Long-only is an MVP recommendation, not a user-supplied hard constraint. |
| Runtime | Server can run 24/7; equity evaluation/execution follows actual market sessions and holidays. Off-hours are for data maintenance, backtests and reports. |
| Data provider | Angel One SmartAPI historical candles (1m, 5m and other supported intervals) and live WebSocket where authorized. |
| Data abstraction | Provider-independent normalized instruments, ticks/snapshots and OHLCV candles. |
| NSE MCP | Two servers for separate informational research: CM market and Bhavcopy. Neither drives trading decisions. |
| Order execution | Build our own paper broker first. Do not route initial orders to Angel One or another actual broker. |
| Future live execution | Replaceable provider adapters; user-connected individual accounts only after approval. |
| Strategy creation | Structured no-code rule builder; optional natural language drafting later. |
| Strategy evaluation | Deterministic engine with explicit state, immutable versions and auditable signals. |
| Backtest | Replay the same strategy/risk logic with a simulated clock and broker. |
| Frontend | React + Vite + Tailwind; TypeScript and shadcn/ui recommended; responsive original UI. |
| Backend | FastAPI/Python; PostgreSQL; Redis; asyncio workers; Redis Streams when event-driven flows begin. |
| Deployment | Docker Compose, initially a private single deployment. AWS EC2 is a possible target; size based on measurement. |
| AI | Claude Code during development; Claude API or other approved LLM later in product. AI drafts/explains, never decides or executes trades. |

## 3. User journeys

### A. Private market research
1. Sign in; search instruments.
2. Add a watchlist, choose timeframe and view authorized candles/indicator overlays.
3. Inspect market research using explicitly separated NSE MCP features with source and freshness labels.
4. Save scanner conditions and view matches with reasons. No orders from a scanner alone.

### B. Define and backtest a strategy
1. Create a draft in Strategy Builder.
2. Choose universe, timeframe, entry/exit groups, sizing, risk limits, session and re-entry behavior.
3. Validate required inputs, data dependencies, lookback and supported operators.
4. Save a version; run a historical backtest with initial virtual capital and explicit fee/slippage/fill assumptions.
5. Inspect net and gross returns, drawdown, equity curve, trades and rejected signals. A backtest is not a promise of live results.

### C. Forward simulation / personal paper trading
1. Create a virtual account and choose a validated strategy version.
2. Configure deployment capital, watchlist and active session.
3. Explicitly deploy in PAPER mode.
4. The server consumes authorized market events; evaluates closed candles; logs signals; performs risk checks; requests paper orders; simulates fills; updates the ledger and positions.
5. Monitor strategy status, positions, orders and net P&L. Pause new entries or stop safely, with explicit behavior for outstanding positions.
6. Restart or recover without duplicating executions. User can reset a paper account through an audited, deliberate action, never changing historical runs silently.

### D. Future live execution (deferred)
1. User associates an approved broker account using supported authentication.
2. User defines permissions, reviews strategy/version/risk settings and explicitly enables a live deployment.
3. Broker adapter submits valid requests, reconciles acknowledgements and actual fills and provides accurate order/position status.
4. Live execution is a separately approved release, not a switch on the paper MVP.

## 4. Product modules

The original seven core modules are retained, with surrounding platform services:

| Module | Responsibility |
|---|---|
| Market Data Engine | Provider auth, instrument mapping, historical OHLCV, live feed, normalization, recovery and freshness. |
| Technical Indicator Engine | Reusable mathematical indicators and candle features, deterministic and tested. |
| Stock Scanner | Rule-based universe filtering and match explanations, no trading authority. |
| Strategy Engine | Structured strategy definitions, validation, versions, evaluations, signals and deployment state. |
| Risk Management Engine | Account and deployment constraints, stale-data checks and order authorization. |
| Order Execution / Paper Broker | Simulated order lifecycle, fills, positions, account ledger and broker adapter abstraction. |
| Backtesting Engine | Historical replay, simulated execution, results and metrics, without future-data leakage. |

Supporting modules: authentication and tenancy, Market Watch, NSE MCP research, watchlists, reports, deployment orchestration, audit/monitoring, AI assistant, and future broker connections.

## 5. Frontend information architecture

- **Dashboard:** private simulation equity, realized/unrealized P&L, active deployments, alerts and worker status.
- **Market Watch:** instrument search, watchlists, charts/timeframes, indicators, current data quality/freshness.
- **Market Research:** separate read-only NSE MCP queries; no automation or execution links.
- **Scanner:** saved scans, AND/OR conditions, matches, run timestamps and explanations.
- **Strategies:** draft/editor, validations, versions, cloning and lifecycle.
- **Backtesting:** configuration, job status, equity curve, drawdowns, trade breakdown, assumptions and export.
- **Deployments:** active strategy versions, state, stop/pause/resume, logs, signal outcomes and runtime health.
- **Paper Trading:** virtual account balance, funds reserved, order book, trade book, positions, P&L and reset audit.
- **Risk Management:** allocation, exposure, loss limits and emergency controls.
- **Analytics/Logs:** strategy comparisons, performance reports, activity and errors.
- **AI Assistant:** optional later module, read-only explanations and strategy drafts.
- **Broker Connections:** initially disabled future functionality; do not represent a real broker as connected.
- **Settings:** identity, permitted connections, timezone and preferences.

Deliver pages progressively. Do not populate unfinished screens with misleading fake functionality. All mock financial values clearly marked synthetic.

## 6. Product references, not reproduction targets

- Tradetron: strong functional reference for no-code strategy definition, backtest, strategy deployment, paper/live workflow and future marketplace. Its published scale is self-reported and not an independently audited ranking.
- AlgoTest: reference for historical analysis, backtesting, forward testing and broker integration (especially derivatives).
- OpenAlgo: open-source self-hosted integration reference; analyzer sandbox is private/single-user, not a proven multi-tenant SaaS execution service. If considering its code, review AGPL licensing and other obligations before reuse.
- Upstox Sandbox: free integration-test environment with sandbox-only tokens and supported order operations, not established as a full market-driven multi-user paper broker.
- Alpaca: free paper trading for US markets; not an NSE equity solution.

Use references for functionality and engineering ideas. Build a distinct visual design and original implementation.

## 7. Release boundaries, licensing and compliance

**Private development:** synthetic market data and/or appropriately authorized datasets. Review Angel One SmartAPI terms and the permitted use of a personal account before consuming its data. A private test is not automatically a blanket data-license permission.

**NSE MCP:** free access does not imply commercial permission. NSE describes the service for informational and educational use, not real-time trading or commercial products; its disclaimer restricts redistribution and commercial exploitation and does not confer AI training/fine-tuning rights. Keep it separated from order/strategy pipelines. No raw or derived data redistribution without appropriate rights. Do not scrape undocumented NSE endpoints; they were investigated in the discussion but rejected as the chosen integration method.

**SaaS/public release:** regulatory and data-rights review is a hard release gate. SEBI has warned about unauthorized public virtual-trading platforms. Its 8 May 2026 circular, effective 1 July 2026, prescribes a 30-day lag for specified educational sharing/use under conditions. This is not a general authorization for public paper trading. Confirm the proposed service, data sources, display, simulation, retention, AI processing, and broker execution with qualified advisers, providers and applicable exchange rules before launch. Future live execution may require broker integration approvals, algo-provider empanelment or other registration; do not assume eligibility.

**Do not build a secret live mode.** The initial service has only paper order interfaces and no production broker order credentials. Never claim simulation results guarantee profit.

## 8. Data and trading decisions still open

- Phase 0: final product name, repository layout and authentication choices.
- Phase 1: exact Angel One current authentication, API schemas, data rights, limits, market subscription behavior and dataset scope.
- Phase 3: first set of technical indicators and validation reference data.
- Phase 5: two or three concrete user-authored strategies, all entry/exit rules, lookback, missing-data behavior and re-entry semantics.
- Phase 6: virtual capital defaults, fee parameters, fill/slippage model, supported order types, square-off and reset rules.
- Phase 7: performance metrics, historical dataset quality and validation period.
- Phase 9: model provider and user/data permissions, budget and allowed tool scope.
- Phase 10+: regulatory review, market-data license, SaaS tenancy operating model, broker agreements, billing and any marketplace requirements.

## 9. Source references

- Angel One SmartAPI documentation: https://smartapi.angelone.in/docs/MarketData
- NSE MCP: https://www.nseindia.in/nse-mcp
- NSE Terms of Use: https://www.nseindia.in/static/nse-terms-of-use
- NSE market timings: https://www.nseindia.in/static/market-data/market-timings
- NSE data subscriptions: https://www.nse.in/static/market-data/real-time-data-subscription
- SEBI educational price-data circular (8 May 2026): https://www.sebi.gov.in/legal/circulars/may-2026/norms-for-sharing-and-usage-of-price-data-for-educational-purposes_101293.html
- SEBI warning on unauthorized virtual trading: https://www.sebi.gov.in/sebi_data/attachdocs/may-2025/1746683724445.pdf
- SEBI retail algo implementation circular: https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html
- Angel One static IP requirements: https://smartapi.angelone.in/exchange-regulations
- Tradetron: https://tradetron.tech/
- AlgoTest: https://algotest.in/
- OpenAlgo: https://docs.openalgo.in/
- Upstox Sandbox: https://upstox.com/developer/api-documentation/sandbox/

Verify current provider documentation and terms when each phase begins. These are planning references, not authorization to use any particular data.

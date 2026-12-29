# System Architecture

## 1. Architectural approach
Start as a modular monolith: one typed backend codebase with strong internal module boundaries, PostgreSQL as durable source of truth, Redis for cache and event transport, plus independent worker processes. Separate API, ingestion, strategy and backtest processes as their phases arrive. Do not introduce a microservice for each module.

The same domain logic runs in historical replay and private paper mode. The only differences should be clock, data source and execution simulator/adapter. A future live execution adapter is a separate, privileged component and approval gate.

```mermaid
flowchart TD
  UI[React / Vite UI] --> API[FastAPI / Auth / Tenant context]
  API --> DB[(PostgreSQL)]
  API --> RESEARCH[NSE MCP research service]
  RESEARCH --> MCP[Two NSE MCP endpoints]
  API --> AI[AI read-only copilot - later]
  AI --> API
  AP[Authorized data provider or synthetic fixture] --> MD[Market data worker]
  MD --> DB
  MD --> REDIS[(Redis cache / Streams)]
  REDIS --> IE[Indicator engine]
  IE --> RULES[Shared rule evaluator]
  RULES --> SCAN[Scanner results]
  RULES --> SE[Deployment / strategy evaluator]
  SE --> RISK[Risk engine]
  RISK --> PAPER[Paper broker]
  PAPER --> DB
  DB --> API
  HIST[Historical replay / simulated clock] --> IE
  HIST --> SE
  RISK -. approved future release .-> LIVE[Live broker adapter - not in MVP]
```

NSE MCP and AI research are separate from the trade path. The historical replay process uses isolated state and its own simulated account, not the running forward simulation portfolio. In Phase 0, build just the app shell and persistence foundation; add workers when needed.

## 2. Recommended repository structure

```text
.
├── CLAUDE.md
├── docs/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── core/        # settings, auth, tenancy, errors, logging
│   │   ├── db/          # SQLAlchemy models and repos
│   │   ├── market_data/
│   │   ├── research/
│   │   ├── indicators/
│   │   ├── rules/
│   │   ├── scanner/
│   │   ├── strategies/
│   │   ├── risk/
│   │   ├── execution/
│   │   ├── portfolio/
│   │   ├── backtest/
│   │   ├── deployments/
│   │   ├── ai/
│   │   └── workers/
│   ├── migrations/
│   └── tests/
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   ├── features/
│   │   ├── components/
│   │   └── lib/
│   └── tests/
├── docker-compose.yml
└── .env.example
```

This is a suggested layout, not a mandate to create placeholder directories or rewrite an existing repository. Use existing conventions when appropriate.

## 3. Technology choices

| Concern | Initial choice |
|---|---|
| Runtime/API | Python 3.12+, FastAPI, Pydantic, typed interfaces |
| PostgreSQL access | SQLAlchemy + Alembic recommended |
| Frontend | React, Vite, TypeScript, Tailwind CSS, shadcn/ui |
| Charts | Lightweight Charts; respect package license/attribution requirements |
| Cache/events | Redis; Redis Streams for durable-ish at-least-once worker delivery, backed by PostgreSQL authoritative state |
| Workers | asyncio for I/O; process-based CPU workers for costly backtest jobs if required |
| Calculation | NumPy/Pandas; TA-Lib or equivalent only where installation/licensing/accuracy fit |
| Persistence | PostgreSQL, optionally TimescaleDB once query/load measurements justify it |
| Integrations | Python SmartAPI adapter; Python MCP SDK; Anthropic API adapter later |
| Deployment | Docker Compose; EC2 or equivalent private compute |
| Telemetry | Structured logs, Prometheus/Grafana, alerts |

Versions other than the recommended Python baseline should be selected and pinned based on repository compatibility. Secrets only in authorized environment/secret store. Provide mock/synthetic development mode by default.

## 4. Domain boundaries

| Service / module | Input | Output | Responsibility |
|---|---|---|---|
| Auth / tenant context | Authenticated request | Principal, tenant, roles | Authorization and identity, tenant-scoped operations |
| Instrument catalog | Provider identifiers | Stable internal instrument ID | Mapping, exchange, segment, precision/tick/lot size, effective validity |
| Market data | Raw provider candle/snapshot | Normalized data event | Data quality, permissions, freshness, duplicates and backfill |
| Research | Authorized read-only query | Structured facts and timestamp | NSE MCP integration, isolated from execution |
| Indicators | Finalized candles | Derived values and warm-up status | Reusable deterministic calculations |
| Rules | Validated expression + context | True/false/unknown and reason | Shared condition evaluation |
| Scanner | Universe + conditions | Match list | Candidate screening only |
| Strategies | Strategy version + event + state | Signal or no action | Stateful entry/exit evaluation |
| Risk | Signal/order intent + account state | Approved/rejected decision | Guardrail enforcement and reservations |
| Broker abstraction | Authorized order intent | Order/fill/status | Initial implementation paper-only |
| Portfolio | Fill and ledger events | Funds/positions/P&L | Accounting and reconciliation |
| Backtest | Strategy version + dataset + assumptions | Run report | Simulated clock, historical replay, isolation, reproducibility |
| Deployment | Config + strategy version | Runtime/state | Scheduling, subscriptions and recovery |
| AI | Authorized user questions/drafts | Explanations / rule proposal | No execution authority |

## 5. Conceptual persistence model

Treat this as domain design, not a final migration schema. Introduce tables only as the phase needs them.

- identity: users, tenants, tenant_memberships, sessions/roles, audit events.
- instruments: instruments, symbol/provider mappings, effective dates, eligible market universes, watchlists/members.
- market data: candles keyed by instrument, interval, timestamp, source and revision; optional snapshots; ingestion progress and gaps; data rights/scope metadata.
- rules: saved scanners, scanner versions, result runs and matches.
- strategies: strategies, immutable strategy_versions, deployment parameter overrides, deployment status/configuration, runtime checkpoints and signal decisions.
- execution: paper accounts, immutable ledger entries, orders, order status events, fills, reserved funds, position projections, risk decisions.
- backtests: run parameters, isolated account, data version/provenance, execution assumptions, result metrics and trade records.
- operations: outbox, processed-event keys, jobs, error/audit records, connection health.
- future: broker connection metadata, encrypted credential references and live execution entities (not created until approved).

All tenant-owned records require tenant scope, ownership authorization and referential consistency. Shared instrument/market-data datasets require explicit source/license entitlement checks, not blanket global sharing. Use unique constraints for identifiers, idempotency and candle deduplication. Use fixed-precision decimal or integer minor/tick units for money and quantities as appropriate; avoid float accounting.

## 6. Data contracts

### Normalized candle
```json
{
  "instrument_id": "demo-nse-equity-001",
  "exchange": "NSE",
  "timeframe": "1m",
  "open_time": "2026-12-29T03:45:00Z",
  "close_time": "2026-12-29T03:46:00Z",
  "open": "100.00",
  "high": "102.00",
  "low": "99.00",
  "close": "101.00",
  "volume": 15000,
  "source": "synthetic",
  "status": "final",
  "revision": 1
}
```

Example only. Store event timestamps in UTC; convert exchange sessions and UI to Asia/Kolkata. Treat open-time vs close-time and cumulative vs interval volume according to the verified provider schema. Distinguish partial/provisional/final/corrected candles and reject impossible price ranges. Never silently fill a missing interval with fabricated trades.

### Event envelope
```json
{
  "event_id": "unique-id",
  "type": "market.candle_closed",
  "schema_version": 1,
  "occurred_at": "2026-12-29T03:46:00Z",
  "correlation_id": "trace-id",
  "source": "synthetic",
  "payload": {}
}
```

Proposed event types: market.candle_closed, market.data_stale, indicator.updated, scanner.matched, strategy.signal_generated, risk.approved, risk.rejected, paper.order_updated, paper.fill_created, portfolio.updated, deployment.state_changed, backtest.completed.

Trade-related events carry a verified tenant/account/deployment ID. Event IDs and deduplication keys are independent of delivery attempts. Schema versions support backwards compatibility. Preserve per-instrument/deployment ordering where semantics require it.

## 7. Ingestion and execution

1. Provider adapter authenticates and maps instrument identifiers.
2. Historical API backfills and reconciles candles; live feed provides authorized updates.
3. Normalize/validate data; persist final candles and emit events via a transactional outbox or equivalent reliable pattern.
4. Indicator worker updates relevant dependencies once per unique instrument/timeframe/parameters/candle revision.
5. Scanner and strategy engines evaluate only relevant events for active deployments.
6. Strategy emits an idempotent intent; account risk validates current state and reserves funds atomically.
7. Paper broker creates pending order, simulates fills according to subsequent eligible observation, persists ledger and updates position/account projections.
8. UI receives state updates via API/WebSocket/SSE as appropriate; UI never places an automatic order itself.
9. Worker checkpoints, health checks, recovery and reprocessing handle failures.

At-least-once delivery is expected. Do not claim exactly-once external side effects. Use idempotent processing, database transactions, event keys, locks where necessary and reconciliation. A timeout does not equal a failed order.

## 8. API route families (illustrative, design per phase)

- /api/v1/auth, /api/v1/me, /api/v1/tenants
- /api/v1/instruments, /api/v1/watchlists, /api/v1/market/candles
- /api/v1/research/...
- /api/v1/indicators, /api/v1/scanners
- /api/v1/strategies, /api/v1/strategy-versions
- /api/v1/paper/accounts, /orders, /fills, /positions, /portfolio
- /api/v1/backtests
- /api/v1/deployments, /signals, /risk
- /api/v1/ai (later)
- /health/live, /health/ready, protected metrics

Specify payloads, auth scopes, validation and error semantics when implementing; do not add actual broker order routes to the initial deployment.

## 9. Market sessions, scheduling and feeds

Normal cash equities generally trade 09:15–15:30 IST on exchange trading days. Use an exchange calendar (including special sessions/holidays) rather than weekday checks alone. Define session windows for subscriptions, entries, exits, cooldown and end-of-session behavior. Outside applicable sessions, maintain service uptime, historical ingestion/backtests and audits, but do not pretend the market is continuously open.

Use WebSocket streaming for authorized market data, not high-frequency request polling. Candle polling/backfill remains limited, provider-compliant and only within authorized usage. Final candles must be reconciled: snapshots may miss true trade highs/lows/volumes. Do not use NSE MCP as an execution feed.

## 10. Scale and reliability

Begin with synthetic datasets and small watchlists, then scale to the intended monitored universe after rate-limit/data-license and performance validation. Deduplicate shared per-instrument indicator work. Store only needed data. Backtests run asynchronously and must not starve data ingestion or paper execution; bound per-tenant concurrency and queue sizes. Never silently drop finance-critical events; record gaps and invalidate affected evaluations.

Use independent API/worker health metrics and alerts. Start with Docker Compose and one suitable private machine; later split DB, ingestion/runtime/backtest workers if measured resources demand it. Live trading warrants stronger operational isolation and explicit approvals.

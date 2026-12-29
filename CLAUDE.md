# Claude Code — Project Instructions

## Identity and scope
Build an original, modular, SaaS-ready algorithmic trading research and simulation platform for Indian equities. The initial deployment is private, single-user paper trading and strategy development; the architecture must permit later tenant isolation and broker adapters. No real-money trading or public SaaS market-data distribution is authorized by this brief.

## Read in this order
1. [Project context](docs/PROJECT_CONTEXT.md): finalized decisions, restrictions and deferred work.
2. [Development roadmap](docs/DEVELOPMENT_ROADMAP.md): phase order, acceptance criteria and documentation gates.
3. [Architecture](docs/ARCHITECTURE.md): service boundaries, data contracts, persistence and event flow.
4. Read the specific module document before implementing its phase:
   - [Angel One integration](docs/integrations/ANGEL_ONE.md)
   - [NSE MCP integration](docs/integrations/NSE_MCP.md)
   - [Strategy engine](docs/STRATEGY_ENGINE.md)
   - [Paper broker and backtesting](docs/PAPER_BROKER_BACKTEST.md)
   - [AI integration](docs/AI_INTEGRATION.md)
   - [Testing and operations](docs/TESTING_OPERATIONS.md)

## Implementation workflow
- The roadmap is the source of truth. Implement only the phase and subtask the owner explicitly approves. Do not generate all phases at once.
- At the beginning of each phase, inspect the repository, summarize the existing state and proposed changes, read the relevant API documentation supplied by the owner, and identify missing details or decisions.
- Do not invent API endpoints, credentials, required headers, payload fields, token lifecycle, rate limits, terms, fee rates, or broker behavior. If not documented, use an interface, configuration, fixture or mock and label it as such.
- Keep prompts and progress reports concise. Separate known facts, assumptions, outstanding decisions, and tests. Do not propose disruptive schema or stack rewrites unless necessary.
- Preserve working functionality and existing code conventions. Use incremental commits, migrations, repeatable setup, typed contracts, tests and clear error handling.
- On completion: run relevant tests, build the frontend where applicable, report failures and limitations honestly, provide how to run/test and the next phase's documentation checklist. Update the documentation and phase status only after verification.
- No new external service, paid resource, production deployment, or live order functionality without owner approval.

## Core stack
Python 3.12+ / FastAPI, PostgreSQL, Redis and Redis Streams, Python asyncio workers, React + Vite + TypeScript, Tailwind CSS, shadcn/ui, Lightweight Charts, NumPy/Pandas and an optional verified indicator library. Docker Compose initially; Prometheus/Grafana for production monitoring. TimescaleDB is optional, based on measured storage needs. Use a modular monolith plus independent worker processes instead of premature microservices/Kafka/Kubernetes.

## Non-negotiable safety and engineering constraints
- Never build or enable real order submission during the private paper MVP. No live credentials, no order endpoint calls, and no hidden switching from paper to live. All fills must be labeled simulated. One exception, approved by the owner on 2026-12-29: the owner may log in to Angel One for **market data only**, through the `angel-one` command, typing all secrets personally.
- The data plane used for simulation must be synthetic or appropriately authorized. Angel One is the proposed private development market data source, subject to applicable permission; NSE MCP is a separate informational research module. Do not use NSE MCP output to trigger orders or automated trading, redistribute its data, train/fine-tune models on it, or assume commercial usage rights.
- Public launch (including virtual trading) requires documented data-use rights, review of applicable SEBI/NSE/broker rules and approval of the operating model. A delay alone is not permission.
- Build deterministic rule evaluation and risk checks: the model is never the signal generator, position-sizing authority, or order executor. Claude may draft validated strategy definitions and explain results within access and data-use boundaries.
- Tenant context must be validated on every request and job. Never trust tenant IDs supplied by external clients. Prevent cross-tenant access. Do not put secrets or unfiltered personal data into logs, prompts, files, or version control.
- Validate data timestamps, source, freshness, market sessions, missing data and indicator warm-up. Use finalized candles for the initial evaluator. Never backtest with future data or the same already-observed ideal price.
- Signals, orders and fills must be idempotent, durable, traceable and recoverable. Store immutable strategy versions with deployments. Test concurrency, partial fills and restarts.

## Starting state (2026-12-29)
Phase 0 is implemented, verified and accepted by the owner; see [Local setup](docs/SETUP.md) for commands and the rules new code must keep. Phases 1A (provider interface, candle format, synthetic data) and 1C (import, storage, larger timeframes, candle API; synthetic data only) are implemented; see [Market data](docs/MARKET_DATA.md). The offline part of 1B (Angel One login and stock list) is built and switched off; its live check is approved and not finished; 1D needs explicit approval. Never add an order address to `angel_one/client.py`. The Angel One documentation has been read but not tested; see [findings](docs/integrations/ANGEL_ONE.md#findings-from-the-official-documentation). Do not assume the supplied NSE MCP tool schemas are live-verified or that any broker API is configured.

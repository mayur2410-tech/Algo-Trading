# Algo Trading Platform

A private, paper-only algorithmic trading research platform for Indian equities. **Phase 0 (foundation) is built:** accounts, sessions, tenant isolation and the app shell. Phases 1A and 1C add candle storage, an import command and a read-only candle API, using invented test data only, with nothing visible in the app yet. There is no real market data, strategy, simulation or broker functionality.

Quick start (details in [Local setup](docs/SETUP.md)):

```powershell
Copy-Item .env.example .env
```

```powershell
docker compose up -d --build --wait
```

Then open http://localhost:5173.

# Documentation Handoff

This directory contains the planning context and implementation specification from the ChatGPT discussion on 29 December 2026. It is not a trading strategy recommendation, or authorization to use market data commercially.

## Use with Claude Code

1. Copy the contents of this directory into your project's root so `CLAUDE.md` is at the repository root and `docs/` is adjacent.
2. Start Claude Code in the project directory.
3. Give it this task:

```text
Read CLAUDE.md and the relevant docs. Inspect my existing repository first.
We are starting Phase 0 only. Confirm scope and plan before implementation.
Do not begin future phases or connect any real trading execution.
After completing Phase 0, run the required tests, report evidence and tell me
exactly which Angel One documentation I need to provide for Phase 1.
```

When Phase 0 is verified, supply the relevant Phase 1 API docs, approve that phase, and repeat for each module. Keep current API documentation under the integrations folder or separately referenced; do not commit actual credentials.

## Documentation index

| File | Content |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Concise instructions and non-negotiable implementation constraints |
| [Project context](docs/PROJECT_CONTEXT.md) | Product decisions, seven modules, user workflows, scope and compliance boundaries |
| [Local setup](docs/SETUP.md) | Run, test and develop the application; rules for new code |
| [Market data](docs/MARKET_DATA.md) | Candle format, provider interface, synthetic data and its faults |
| [Architecture](docs/ARCHITECTURE.md) | Stack, boundaries, event flow, storage and data contracts |
| [Development roadmap](docs/DEVELOPMENT_ROADMAP.md) | Detailed Phase 0–11 tasks, owner input/doc gates and acceptance |
| [Strategy engine](docs/STRATEGY_ENGINE.md) | Rule DSL, validation, state, deployment, evaluator and idempotency |
| [Paper broker and backtesting](docs/PAPER_BROKER_BACKTEST.md) | Risk, ledger, fill model, backtesting and metrics |
| [AI integration](docs/AI_INTEGRATION.md) | Claude Code vs model API, AI builder and read-only copilot |
| [Angel One integration](docs/integrations/ANGEL_ONE.md) | Known candle endpoints/intervals, live feed plan and missing docs |
| [NSE MCP integration](docs/integrations/NSE_MCP.md) | Both servers, all 43 captured tools and argument types |
| [Testing and operations](docs/TESTING_OPERATIONS.md) | Tests, concurrency/recovery, monitoring and release gates |

## Initial milestone
Foundation only. Phase 1 follows after approval and owner-supplied current Angel One documentation. Build personal paper simulation first, with a SaaS-ready architecture. Never implement real broker execution until the future phase is separately approved. Actual commercial data rights and Indian regulatory model still require clarification; use synthetic or appropriately authorized data for development.

No provider API credentials are included.

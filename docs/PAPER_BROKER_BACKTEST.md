# Paper Broker, Risk, Portfolio and Backtesting

## 1. Scope
Build a private order simulator with its own account ledger and no real-money routing. No actual exchange transactions. The initial paper broker consumes synthetic or appropriately authorized market observations. A public virtual trading product is not authorized simply because no money is used; commercial launch remains gated.

Paper trade profits, losses and fills are simulated. The purpose is to validate mechanics and test user-defined algorithms, not guarantee returns.

External sandbox alternatives discussed: Upstox Sandbox is useful for API contract testing; OpenAlgo Analyzer is a self-hosted private testing tool; Alpaca supports US paper equities, not NSE. The owner's decision is to build a custom paper engine rather than make these dependencies.

## 2. Broker abstraction
Define typed commands/results/events rather than letting strategy code import providers.

```python
from typing import Protocol

class BrokerInterface(Protocol):
    async def place_order(self, intent): ...
    async def modify_order(self, order_id, request): ...
    async def cancel_order(self, order_id): ...
    async def get_order(self, order_id): ...
    async def get_orders(self, account): ...
    async def get_fills(self, account): ...
    async def get_positions(self, account): ...
    async def get_funds(self, account): ...
```

Use typed request/result models, authenticated account context, unique intent IDs and explicit paper mode. Methods above are illustrative, not a final API schema. PaperBroker is the only MVP implementation. Future live connectors run in a separately approved execution path; do not implement now, even if credentials are available.

## 3. Virtual account and accounting
Each tenant can have scoped paper accounts; begin with one private account and allow deliberate creation. A backtest uses its own isolated run ledger.

Maintain an immutable journal or equivalent auditable ledger for starting virtual cash, reserved funds, order/fill cash movements, fees, reset and adjustments. Position projection is derived from fills. Account cash available = cash balance less reserved cash; definitions for equity/exposure should be consistent and tested. Use exact decimal/tick/minor units for money; quantities must satisfy instrument precision and eligibility.

For a long-only example using synthetic prices:
- Start with 100,000 virtual INR.
- Buy 10 units at 1,000; before charges remaining cash 90,000.
- Sell 10 at 1,020; before charges final cash 100,200 and gross realized gain 200.
- Net result subtracts simulated costs and slippage. No real funds or returns.

Positions track instrument, executed quantity, cost basis and realized/unrealized P&L. Track separate strategy allocations or internal attribution where multiple deployments share an account, so one strategy cannot incorrectly close another's allocated position. Define lot/cost-basis and attribution method, including partial fills, before implementation.

Paper reset is explicit, audited, and does not erase previous backtest or deployment history. Decide whether reset starts a new account ledger. Never alter prior reported outcomes silently.

## 4. Risk engine

Risk checks before order:
- PAPER mode and authorized tenant/account/deployment.
- Valid strategy version, session and eligible instrument.
- Valid quantity, side, tick/lot size and order type; buy/sell allowed by approved long-only scope.
- Recent complete data and source entitlement.
- Deployment/account exposure and maximum open positions.
- Available cash and reserved capital; evaluate combined positions and outstanding orders.
- Maximum daily simulated loss and strategy/account kill switches.
- Pending order and idempotency checks; configured re-entry/cooldown.
- Exit rules and emergency handling are explicit; blocking new entries must not abandon open positions.

Make approval/reservation atomic with current account state. Use transaction and unique intent key; do not reserve same funds twice. Store approved/rejected decisions with reason, timestamp and config version. A signal cannot bypass risk by calling an execution endpoint.

No investment thresholds or defaults are prescribed; owner defines risk parameters and paper policies. Stops are triggers, not guaranteed execution at a price.

## 5. Order model and lifecycle

Order fields conceptually: tenant, account, intent_id, deployment/version, instrument, side, requested and remaining qty, order type, limit/stop if required, creation/event timestamp, validity, status, reserved funds, fill records, reason, provenance, mode.

```mermaid
flowchart LR
 NEW[Created] --> VALID{Validated?}
 VALID -->|No| REJ[Rejected]
 VALID -->|Yes| PEN[Pending]
 PEN --> PAR[Partially filled]
 PEN --> FIL[Filled]
 PAR --> FIL
 PEN --> CAN[Cancelled]
 PAR --> CAN
 PEN --> EXP[Expired]
 PAR --> EXP
```

Modify/cancel only valid states; cancellation releases residual reservations. Partial fill changes actual quantity and keeps remaining order amount. Filled/cancelled/expired states are terminal except explicitly recorded corrections. Duplicate/retried requests return existing order outcome. A strategy signal cannot be interpreted as a completed trade.

## 6. Fill simulation

### Historical candles
A strategy evaluating a bar close can only act when that bar is known. Simplest baseline: a market order generated at close is eligible no earlier than the next observed tradable bar/open (with declared slippage/fees), subject to order validity and session. Do not use the same candle high/low/close as a fill that could not actually have been known at decision time.

For limit/stop/stop-limit orders, OHLC does not reveal path or queue priority. If both an exit target and stop are touched in one bar, specify conservative deterministic precedence or mark outcome ambiguous; never optimistically choose the profitable path by default. Handle gaps, zero/missing volume, sessions and tick precision. A touched level is not proof of fill. Model liquidity/volume participation and partial fills only with explicitly defined assumptions. For candle-only tests, a simpler fully disclosed conservative model may precede a richer microstructure simulation.

### Forward paper
Use the next eligible authorized observation after simulated order creation. Respect source time, delays and data quality. If quote depth/spread is unavailable, explicitly model fills as estimates, not actual execution prices. Handle stale data and disconnect. Do not use NSE MCP snapshots for execution.

Model parameters must be recorded per run/deployment: price reference, latency, slippage, fees, spread proxy, fill policy, order validity, ambiguous-bar policy and version. Any assumptions invented for synthetic testing are marked as synthetic and not legal brokerage rates.

## 7. Paper APIs and interface
Representative route families, all authenticated with tenant scope:
- POST /api/v1/paper/accounts, GET account/funds, explicit audited reset.
- POST /api/v1/paper/orders, PATCH order and POST cancel as chosen route convention.
- GET orders, order details/status, fills/trades.
- GET positions, ledger, equity/portfolio and metrics.
- Risk settings and action log.

UI: PAPER label throughout; virtual funds/reserved cash, pending/filled orders, position quantities, simulated P&L, data/fee assumptions and risk rejection reasons. No live broker connection in MVP.

## 8. Backtest engine

### Input and provenance
- Strategy version/hash and overrides; point-in-time universe and instrument data.
- Dataset identifier, source/rights, revisions, exchange calendar, warm-up window, requested range and bar quality.
- Initial virtual capital, fee/slippage/fill model, risk config and engine version.
- Explicit raw vs adjusted corporate action handling; never mix adjusted history with unadjusted simulated fill prices without a consistent policy.
- Reproducible seed if stochastic fills exist (prefer deterministic baseline).

### Replay sequence
1. Load eligible instruments and chronological data with required past warm-up only.
2. Advance simulated market clock.
3. Make current event and prior history available; update indicators; evaluate strategy.
4. Record signal/risk decision; enqueue eligible paper order.
5. At subsequent eligible observations, simulate fills with same paper/risk/ledger core; process exits and fees.
6. Calculate equity and record event history; repeat until end of range.
7. Apply explicit end-of-run open-position treatment (mark-to-market vs simulated close); label assumption.
8. Produce run results, warnings, audit trace and summary. Never modify a live forward-paper account.

### Accuracy controls
- No look-ahead or future bar access; multi-timeframe evaluation only when higher bar closes.
- Use historical constituents, delisted symbols and mapping validity as appropriate; disclose unavailable point-in-time data to avoid survivorship bias.
- Do not silently interpolate prices across trading halts/missing data.
- Respect holidays, sessions and symbol changes; verify corporate action events if authorized.
- Include costs, slippage, ambiguous fills and realistic constraints.
- Separate in-sample research, out-of-sample evaluation and subsequent forward testing to reduce overfitting.
- Run small verified fixtures before full history. Bound CPU and memory; queue jobs and allow cancellation.

### Results
- Gross and net P&L, return (%), starting and ending equity, equity curve.
- Maximum drawdown: peak-to-trough decline from running equity peak, both amount and % (define denominator and handle zero).
- Total completed trades, wins/losses/breakeven, win rate (define denominator); profit factor = gross winning P&L / absolute gross losing P&L; handle zero losses explicitly.
- Fees, slippage assumptions, exposure, number of rejected signals/orders and fill timing.
- Per-symbol/per-strategy outcomes, monthly/day grouping if valid, trade and signal detail.
- Dataset/engine/strategy version, execution assumptions and warnings.

Historical metrics are simulations, not forecasts. Avoid misleading performance claims.

## 9. Test scenarios
- Known buy/sell fixture, exact ledger reconciliation after charges.
- Not enough cash; wrong tenant; duplicate intents; simultaneous signal reservation.
- Pending market order, limit never touched, partial fill/cancel and invalid quantity.
- Gap below stop, ambiguous target and stop in same bar, stale/no feed.
- Worker restart with pending/open position; duplicate fill event.
- Same backtest config produces identical outcomes; signal knows no future bar; replay cannot touch paper account.
- Corporate action or incomplete data rejected/warned based on policy.
- Stop/pause controls and end-of-session behavior consistent.

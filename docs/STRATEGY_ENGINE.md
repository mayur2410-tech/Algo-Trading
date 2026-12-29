# Strategy Engine and Shared Rule Evaluator

## 1. Purpose and boundaries
Strategies are the product core. A strategy defines eligibility, deterministic entry/exit conditions, sizing, risk/session constraints and execution preferences. The scanner merely finds matches; the strategy evaluates state and generates intents. Risk and execution remain independent. The engine may not call real broker APIs or an LLM to make execution decisions.

Build rule evaluation in Phase 4, strategy versioning/evaluation in Phase 5, simulated execution in Phase 6, historical replay in Phase 7, and the continuous deployment runtime in Phase 8.

## 2. Definitions
- **Strategy:** logical named artifact and editable draft.
- **Strategy version:** validated immutable expression/config revision.
- **Universe:** explicit point-in-time set of eligible instruments; historical index memberships require appropriate source and validity dates; MVP watchlists.
- **Deployment:** instance bound to strategy version, parameter overrides, account, universe, mode, session, risk policy and runtime state.
- **Evaluation:** calculation against a specific finalized candle and context.
- **Signal:** immutable action intent plus reason and idempotency key; not an order or fill.
- **Order:** authorized simulated execution request; the paper broker returns status/fills.
- **Position:** projection of executed fills and current valuation; not derived from signals alone.

## 3. Rule language (DSL)
Use a typed, versioned JSON expression tree. Avoid arbitrary code, eval, exec, user-generated SQL, dynamic imports or unbounded recursion. Drafts can be incomplete; validated versions cannot.

### Operands
- Constants: numeric, boolean or enum with units and bounds.
- Candle fields: open/high/low/close/volume of a declared finalized bar, previous bar index.
- Registered indicator: name, validated parameters, input source and timeframe.
- Position context: open quantity, average cost, age, realized/unrealized metrics where defined.
- Session context: authorized time and state; not host wall time in a backtest.

### Operators
- Numeric comparisons: gt, gte, lt, lte, eq (define numeric tolerance).
- Boolean AND/OR (nested groups, bounded depth); add NOT with explicit three-valued semantics if needed.
- crosses_above and crosses_below using the previous and current valid paired values.
- Time/session predicates and price-action constraints as approved.
- Future extension: multi-timeframe conditions only with correct bar availability timestamps, no incomplete future bar access.

### Truth model
TRUE, FALSE, UNKNOWN. A missing/warm-up/stale operand yields UNKNOWN. AND is false if any child is false, true if all true, otherwise unknown. OR is true if any child true, false if all false, otherwise unknown. Never turn unknown into a valid entry. An explicit protective exit/risk rule is handled separately, not silently discarded due to an indicator gap.

Crossover example: previous left <= previous right AND current left > current right. Require the two finalized observations and valid inputs. Equality by itself is not a crossing. Tests cover duplicate bars, equal values and gaps. Use specified numeric precision.

## 4. Illustrative strategy definition
This example is a schema design aid for synthetic fixtures, not a recommended trading strategy. Field names may be refined with the owner before Phase 5.

```json
{
  "schema_version": 1,
  "name": "Synthetic crossover test",
  "universe": {"type": "watchlist", "ref": "DEMO_WATCHLIST"},
  "timeframe": "5m",
  "evaluation": "final_candle_close",
  "direction": "LONG_ONLY",
  "entry": {
    "type": "group",
    "operator": "AND",
    "conditions": [
      {
        "type": "comparison",
        "operator": "crosses_above",
        "left": {"type": "indicator", "name": "SMA", "params": {"period": 3}},
        "right": {"type": "indicator", "name": "SMA", "params": {"period": 5}}
      }
    ]
  },
  "exit": {
    "type": "comparison",
    "operator": "crosses_below",
    "left": {"type": "indicator", "name": "SMA", "params": {"period": 3}},
    "right": {"type": "indicator", "name": "SMA", "params": {"period": 5}}
  },
  "sizing": {"type": "fixed_quantity", "quantity": 1},
  "session": {"calendar": "NSE_EQUITY", "entry_window": "configured", "end_policy": "configured"},
  "reentry": {"policy": "after_flat_and_new_signal"},
  "risk_policy_ref": "DEMO_RISK_POLICY",
  "execution": {"mode": "PAPER", "order_type": "MARKET", "fill_model": "NEXT_ELIGIBLE_OBSERVATION"}
}
```

The illustrative session and risk references must resolve to approved concrete policies before deployment. Do not auto-fill missing money parameters from AI. Initially restrict position types to approved long-only cash equity research; support more only after design and data decisions.

## 5. Validation and compilation
1. Validate JSON schema/version, unknown fields, type/units, ranges and nesting.
2. Resolve instrument universe, timeframe/calendar, indicator definitions and parameter types.
3. Calculate minimum historical warm-up and event dependencies.
4. Verify entry/exit rules, sizing, session, re-entry, applicable risk policy and execution mode completeness.
5. Compile to immutable typed representation/AST with supported operations; derive deterministic hash/version.
6. Display human-readable rules, missing requirements, warnings and permissions. User reviews and explicitly saves validated version.
7. Cache compiled plan per version and dependencies shared across deployments.

Validate references server-side and tenant-scope every operation. Avoid trusting provider/model/user text as executable instructions.

## 6. Runtime design

```mermaid
sequenceDiagram
 participant M as Authorized Candle Feed / Replay
 participant I as Indicators
 participant E as Strategy Evaluator
 participant S as Signal Store
 participant R as Risk Engine
 participant P as Paper Broker
 participant L as Account Ledger
 M->>I: Final candle event
 I->>E: Dependency values
 E->>E: Check deployment state, session, position, data
 E->>S: Persist unique signal or no-action reason
 S->>R: Order intent
 R->>R: Validate & reserve atomically
 alt Approved
 R->>P: Idempotent paper order request
 P->>L: Simulated fill and accounting events
 L-->>E: Position/order state
 else Rejected
 R-->>S: Rejection reason
 end
```

### Evaluation algorithm
- Clock is provided by runtime: exchange event time for forward mode or replay clock for backtest. Never use current wall clock for historical decisions.
- Filter active deployments by instrument and relevant timeframe; obtain current immutable state and verified candle version.
- Ignore duplicates or explicitly classify late/out-of-order events. No automatic historical trade generation after a finalized candle correction. Recompute reports separately where appropriate.
- Refresh indicator values, check source entitlement/freshness, warm-up, market session and dependencies.
- Evaluate open-position exit rules before considering new entries. Pending exit or entry prevents conflicting intents. Define re-entry/cooldown conditions explicitly.
- If flat and allowed, evaluate entry rules. If true, emit unique intent with version and event provenance. If unknown/no action, log diagnostic or aggregate counts.
- Let account risk authorize, size and reserve against current balances; the evaluator does not assume accepted, filled or profitable.
- Apply actual simulated fill/order state to position state. On rejection/cancel, transition appropriately; track residual or partially filled positions.

### Position runtime state
FLAT -> ENTRY_PENDING -> OPEN/PARTIAL -> EXIT_PENDING -> FLAT (only once closed quantity is zero). Rejections/cancellations/expiry return to the correct state depending on actual fills. Multiple orders must not create imaginary position changes. Keep order status separate from position state.

### Deployment lifecycle
DRAFT -> VALIDATED -> optional BACKTESTED -> READY -> PAPER_RUNNING -> PAUSED / STOPPED / ERROR. Error or pause blocks new entries; explicitly define ongoing exit management and cancellation. Stopped does not imply positions are closed. Re-enable requires validation and user action if safety issue.

## 7. Idempotency, concurrency and recovery
Example deduplication identity: tenant + account + deployment + version + instrument + event/candle identity + action + generation policy. A database unique key blocks duplicate intent; use transactional outbox and durable processed-event records. Use stable order intent IDs and reconcile states before retry. Never rely on an in-memory boolean for preventing duplicate orders.

Serialize operations as needed per deployment/instrument and per account reservation. Competing deployment signals must not overspend accounts. Keep risk validation and reservation atomic. At-least-once stream delivery requires idempotent side effects. Persist deployment/position/order checkpoints. On startup reconcile durable orders and portfolio before accepting new signals.

Store evaluation reason codes (CONDITION_FALSE, WARMUP, STALE_DATA, NOT_IN_SESSION, POSITION_EXISTS, ENTRY_PENDING, RISK_REJECTED, etc.) with as-of timestamps and relevant numeric factors. Protect logs from cross-tenant leaks. Avoid saving all full raw feed records in logs.

## 8. Shared engine for three modes
| Component | Backtest | Private paper forward | Future live |
|---|---|---|---|
| Clock | Simulated | Actual permitted event time | Actual broker/exchange time |
| Market data | Authorized historical/synthetic | Authorized feed/synthetic | Authorized broker/feed |
| Evaluator | Same | Same | Same after compliance review |
| Risk | Same core + mode constraints | Same core + account caps | Broker/real money constraints |
| Execution | Historical fill simulator | Paper broker | Separate approved broker adapter |
| Account state | Isolated ephemeral/run | Tenant paper ledger | Broker reconciliation, separate |

Do not backtest with actual paper account or publish simulation results as live performance. Live mode is a future release.

## 9. UI and API expectations
Strategy builder: name, universe, timeframe, entry/exit rule groups, size/risk/session/re-entry sections, validate button, human-readable preview, version history and clone. Draft VS validated state clear. Deploy UI later binds immutable version to account with explicit PAPER label.

Suggested API families: strategies (CRUD drafts), validate, versions, dependencies/preview, scanner matches, deployment controls, signal/evaluation history. Backend decides true eligibility; client cannot submit arbitrary executable code or bypass risk.

## 10. Test matrix and next decisions
- Simple/nested comparison, cross semantics, unknown inputs, warm-up, invalid AST, version immutability.
- Exit before entry; duplicate evaluation, pending order, partial fill, rejected signal, cooldown and re-entry.
- Out-of-order/corrected candle, stale input, market session transitions, concurrent strategies, worker restart.
- Compare batch replay and incremental event evaluation on the same fixture.
- Owner must supply exact 2–3 strategies and the associated sizing/exit/session rules before Phase 5. Start with small synthetic examples and validate mechanics; do not assume profitable settings.

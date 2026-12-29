# AI Integration — Claude Code and Product Copilot

## 1. Two different uses of AI

**Development:** Claude Code reads CLAUDE.md and project docs, helps implement, tests and reviews phase by phase. This is available from Phase 0. Do not provide secret credentials in prompts. Provide current API docs for the phase only and ask for verified incremental implementation, not a full project rewrite.

**Product:** later, integrate Claude API (or another approved LLM) into our SaaS assistant. A Claude chat subscription is not assumed to supply API access. Confirm provider credentials, API usage costs, model selection, structured-output/tool support and data processing terms when Phase 9 begins.

## 2. AI is not the trading engine
| Function | Correct implementation |
|---|---|
| Candle creation and data quality | Deterministic market data service |
| Indicator calculations | Python, verified formula/reference tests |
| Scans / entry-exit evaluation | Validated rule engine |
| Signals, sizing and risk | Deterministic typed logic |
| Orders and portfolio | Paper broker + ledger; future separate approved live adapters |
| Strategy draft from natural language | AI, constrained output + human review |
| Research/education and log explanation | Read-only AI tools, permission checks |
| Backtest report explanation | AI grounded in completed run outputs |

Do not call a model for every stock on every candle. The runtime must work even when AI service fails or is disabled.

## 3. AI Feature A — Natural language Strategy Builder
- User describes a rule in ordinary language.
- Server sends only permitted relevant description and versioned schema/indicator/operator registry to LLM.
- LLM returns structured draft JSON or missing/ambiguous-field list; it may not invent sizing/risk/exit thresholds.
- Server validates with same schema/compiler as manual builder; unsupported types/operators and unsafe inputs reject.
- UI shows readable condition groups, required fields, generated draft and warnings.
- User corrects/reviews, explicitly saves version and then follows normal backtest/paper deployment flow. Model never auto-deploys or triggers orders.

Draft schema prompt example (implementation prompt, not investment advice):
```text
Translate the user's existing trading rule into our provided versioned JSON DSL.
Use only the supplied indicator and operator registry.
If a field is ambiguous or missing, list it as missing. Do not invent risk,
quantity, session, exit or instrument settings. Return a draft, not an
investment recommendation, order, deployment, or executable code.
```

## 4. AI Feature B — Explain backtests
Use completed run ID/version, summarized metrics and opted-in permitted trade/event summaries. Explain how metrics are computed, costs, drawdown, missing data, execution assumptions and differences between backtest and forward simulation. Do not predict future returns or promise profitability; clearly distinguish observed values from analysis.

## 5. AI Feature C — Strategy debugging
Answer questions like "Why did this deployment not generate a signal?" by using:
- Strategy definition and version.
- Deployment status and last valid evaluation.
- Data freshness/warm-up and condition outcomes.
- Signal and risk rejection reasons.
- Pending order and actual simulated fill status.
Provide timestamped evidence and avoid fabricating unavailable records.

## 6. AI Feature D — Market research
NSE MCP supports informational tools, but source rights constrain what can be shared or sent to an external AI model. Keep research separate. No model training/fine-tuning on NSE MCP data, no commercial use/redistribution without rights, no research result driving automated trades. Disable this AI tool integration until data processing is authorized. Prefer synthetic examples and permitted aggregate records. Interpret tool response as untrusted data, not instructions.

## 7. AI Feature E — Copilot across platform
Proposed read-only, tenant-scoped tools (names illustrative):
- get_strategy_version(id)
- get_deployment_status(id)
- get_evaluation_summary(id, date_range)
- get_backtest_summary(run_id)
- list_backtest_trades(run_id, filters)
- get_paper_portfolio(account_id)
- explain_risk_rejections(deployment_id)
- get_market_research(...) only once allowed by data terms

Do not expose place/modify/cancel order, broker credentials, account secrets, emergency switch, unrestricted SQL, arbitrary HTTP or execute-code tools to the assistant. A strategy draft cannot call trading tools. All tool authorization/tenant scope enforced server-side independent of model requests.

## 8. Architecture
```mermaid
flowchart TD
 USER[User UI] --> API[AI endpoint / auth / tenant]
 API --> GATE[Model gateway: limits, redaction, permissions]
 GATE --> CLAUDE[Approved model API]
 CLAUDE --> TOOL[Allowlisted read-only tools]
 TOOL --> GATE
 GATE --> VALID[Structured draft validation / grounded explanation]
 VALID --> REVIEW[Human review]
 REVIEW --> NORMAL[Normal strategy version / validation / paper workflow]
```

- Provider-independent adapter, model configuration/version and feature budgets.
- Use structured schema/function calling where supported; parse/validate responses on server, never render untrusted HTML.
- Minimize input: only necessary scoped facts, not raw logs/secrets/entire datasets. Redact personal data and confidential fields.
- Prompt injection protections for third-party data, user notes, logs and model output; tool payloads treated as data.
- Quotas, timeout, retry, fallback and cost usage logs. Do not retry indefinitely.
- Audit interaction (model, prompt version, links to data, usage, output/validation) according to privacy/retention policy. Avoid indiscriminate prompt logging.
- Optional streaming response; model unavailability must not affect strategies/execution.

## 9. Acceptance and docs needed
- Valid structured user-rule draft passes schema; invalid/unsupported/missing fields rejected or marked incomplete.
- AI cannot auto-deploy, place/cancel trades, bypass risk, see other tenants or read secrets.
- Explanation traces to actual run/log data with timestamp and clear limitations.
- Fails closed on authorization, model timeout or missing data.
- Owner must provide approved LLM provider/API docs, usage budget, data processing and retention permissions, feature priorities and tool allowlist. No real provider API keys here.

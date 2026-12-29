# Testing, Security and Operations

## 1. Development discipline
Phase-by-phase delivery. Each phase requires runnable tests, clear setup, a report of known limitations and owner approval before next work. Use synthetic fixtures by default; external provider integration tests mocked unless explicit permission, authorized credentials and data scope are provided. Never run real order smoke tests during paper MVP. Do not include credentials, copied data without rights or private account details in repo, test fixtures or logs.

## 2. Test layers
| Layer | Coverage |
|---|---|
| Unit | OHLC aggregation, indicators, rule AST, sizing/limits, money precision, order/position lifecycle, P&L metrics |
| Contract | Angel One documented auth/candle/feed response fixtures and limits; both MCP tool schemas, result parsing, warnings and allowlist |
| Integration | PostgreSQL migrations, tenancy, cache, event outbox/idempotency, paper ledger, job queues, session auth |
| End-to-end | Sign-in, watchlist/chart, draft/version, scanner, backtest, deploy paper, entry/exit, pause/stop, account P&L |
| Resilience | Provider disconnect, stale data, rate-limit, worker restarts, database/Redis interruptions, duplicated/out-of-order events, partial fill |
| Security | Cross-tenant ID attacks, role checks, invalid input/AST, injection, secret redaction, AI prompt injection and tool boundary |
| Performance | Many synthetic instruments/strategies, shared indicators, queued backtests, concurrency reservation, event latency/lag |
| Regulatory/data | Source entitlements, restricted data retention/display, no public release without approvals, no paper-to-live switch |

Regression tests at every phase. Mock interfaces must not hide missing real-world contract details; label tests as offline versus permitted live smoke tests.

## 3. Key invariants
- One unique signal and authorized order request for the same dedup identity, regardless of event retries.
- Quantity/ledger derived from fills, not requested orders; reserved cash released correctly.
- Available cash cannot be overspent through concurrent approvals.
- Paper and backtest accounts separated; no cross-tenant reads, events, cache keys or exports.
- Future data inaccessible to historical evaluator; same version/input/assumptions yields reproducible report.
- Stale/unknown data blocks new entries, no silent invented candles.
- Paused/stopped/error deployments block new entries; position management follows explicit policy.
- No order submission to real endpoints within MVP; no model money or execution authority.

## 4. Environments
- Local dev/test: Docker Compose, synthetic provider, separate test DB/Redis and dummy paper accounts.
- Private staging: same pinned build, controlled authorized data integration where permitted, access restricted to owner/testers.
- Public SaaS: separate release only when data rights, security and regulatory approvals confirmed.
- Future real broker: independently approved infrastructure and secrets, separate mode control and reconciliation.

Use .env.example placeholders, secret manager or local ignored environment file, TLS and least privilege. Encrypt provider/broker credentials at rest as appropriate; rotate/revoke; avoid printing auth headers, TOTP, feed tokens or full request payloads. CI must not run production data/order integrations.

## 5. Operational telemetry
Track request latency/error rates, DB/Redis health, disk/CPU/memory, provider session and heartbeat, last message/final candle/gap counts, ingestion quota, queue lag, processing time, strategy statuses, disabled entry count, order/fill/risk rejection counts, ledger reconciliation failures and backtest queue/resource use. Audit deployment changes, risk parameters, manual paper actions, account resets and AI tool access. Redact PII/secrets and enforce retention/data rights.

Set evidence-based alert thresholds after baseline/load tests. Alert on feed stale/disconnect, sustained processing lag, crashes, ledger mismatch and repeated errors. New entries fail closed when data/state is stale or inconsistent.

## 6. Failure and recovery playbook
- Data outage: mark stale, suspend new entries, reconnect with bounded exponential backoff; authorized recovery/backfill and explicit quality status before resuming.
- Duplicate/late messages: dedup, preserve ordering context and audit; do not retroactively execute corrected historical events.
- Worker crash: restart, reload durable deployment/position/order state, reclaim jobs, reconcile pending fills/reservations and checkpoint; test no duplicate effects.
- Database/queue unavailable: block new actions, do not acknowledge unpersisted finance events; restore and reconcile before allowing entries.
- Accounting mismatch: disable affected account's new entries, preserve logs, reconcile ledger/fills and require reviewed recovery.
- AI unavailable: disable/return error for copilot only; deterministic strategy runtime unaffected.
- Emergency stop: explicitly separate pausing new entries, cancelling pending orders and managing/closing positions; audit authority and chosen behavior. Simulation only initially.

## 7. Deployment path
Docker Compose locally and on private EC2/equivalent. Deploy API/frontend/data workers/Redis/PostgreSQL as needed, reverse proxy with TLS. Backups and restore drills, migration rollback/forward plan, repeatable environment setup. Do not overbuild k3s/Kubernetes or Kafka until scaling evidence.

CI/CD: build and test, lint/typecheck, dependency/secret/container scanning, versioned images, manual promotion to approved environments, migration checks, rollout health checks and rollback. Prometheus/Grafana after core workload exists. Separate backtest CPU/IO workloads from data ingestion and real-time-ish paper evaluation.

## 8. Release gates
1. Private paper MVP: phases 0–8 verified, synthetic/authorized source, no live endpoints.
2. AI: separate model/provider rights, audit and tool isolation verified.
3. Commercial SaaS: regulatory/data rights approval, multi-tenant isolation/load/security tests, per-tenant entitlement and compliance controls.
4. Future live broker: separate owner/legal/broker approval, user authorization, broker reconciliation, risk and security tests, broker rate limits and static IP constraints where applicable.

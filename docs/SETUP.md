# Local Setup and Development

The platform needs no provider credentials and makes no external data calls at runtime.

## Requirements
- Docker with Compose v2
- Node.js 24, only for frontend development outside Docker

## First run

```powershell
Copy-Item .env.example .env
```

Change `POSTGRES_PASSWORD` in `.env` before the first start; PostgreSQL sets it when the volume is created. Then:

```powershell
docker compose up -d --build --wait
```

Migrations run automatically before the API starts. Open http://localhost:5173 and create an account. Each new account gets its own workspace and becomes its owner.

| Service | Address (this machine only) |
|---|---|
| Web app | http://localhost:5173 |
| API docs (development only) | http://127.0.0.1:8010/api/docs |
| Readiness check | http://127.0.0.1:8010/health/ready |
| PostgreSQL | 127.0.0.1:5434 |
| Redis | 127.0.0.1:6380 |

If a port is taken, change it in `.env`.

## Everyday commands

| Task | Command |
|---|---|
| Logs | `docker compose logs -f api` |
| Stop, keep data | `docker compose down` |
| Stop and **delete all local data** | `docker compose down -v` |
| Apply migrations by hand | `docker compose run --rm migrate` |
| Angel One login and stock list | See [Commands](integrations/ANGEL_ONE.md#commands) |
| Import test candles | See [Importing](MARKET_DATA.md#importing) |

## Checks

Backend tests use a separate `algo_test` database, which is dropped and recreated on every run.

```powershell
docker compose run --rm --build test
```

```powershell
docker compose run --rm --build test sh -c "ruff format --check . && ruff check . && mypy"
```

Frontend, from `frontend/` after `npm ci`: `npm run lint`, `npm test`, `npm run build`.

## Development loop
- **Frontend with live reload:** run `docker compose stop web`, then `npm run dev` in `frontend/`. It uses the same address and forwards API calls to the running backend.
- **Backend:** rerun `docker compose up -d --build --wait api` after a change.
- **New migration:** edit `backend/app/db/models.py`, then generate and review it:

```powershell
docker compose run --rm --build -e POSTGRES_DB=algo -v ./backend:/app test alembic revision --autogenerate -m "describe change"
```

## Backend layout

| Path (`backend/app/`) | Responsibility |
|---|---|
| `core/` | Settings, logging, errors, request middleware, password/token primitives, rate limits |
| `db/` | Models and engine |
| `auth/` | Registration, login, sessions |
| `tenancy/` | Verified caller identity and tenant-scoped repositories |
| `market_data/` | Candle format, sessions, providers, import, storage and larger timeframes ([guide](MARKET_DATA.md)) |
| `api/` | Routes, request/response schemas, dependencies |

## Rules new code must keep
- Take `CurrentPrincipal` (or `OwnerPrincipal`) in every non-public route. It authenticates the caller and enforces the CSRF token on state-changing requests. A test fails if a route is left open.
- Read and write tenant-owned tables through a repository built from the principal. Never accept a tenant ID from the client.
- Request models extend `Request` in `api/schemas.py`, which rejects unknown fields.
- Give tenant-owned tables a foreign key to the tenant or membership.

## Security behaviour
- Sessions last 12 hours from sign-in, with no sliding renewal. Only a SHA-256 digest of the token is stored. Sign-out deletes the session on the server.
- Sign-in attempts are limited per account and per address. If Redis is unavailable, sign-in is refused; existing sessions keep working.
- `staging` and `production` refuse to start without `COOKIE_SECURE=true` and explicit `ALLOWED_ORIGINS`.
- The API trusts the client address supplied by the bundled nginx. Never expose the API port publicly.

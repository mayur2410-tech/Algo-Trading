"""Tests run against real PostgreSQL and Redis, in a dedicated *_test database."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text

from app.core.config import Settings
from app.main import create_app

ORIGIN = "http://localhost:5173"
PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session")
def settings() -> Settings:
    settings = Settings(allowed_origins=[ORIGIN], environment="test", cookie_secure=False)
    assert settings.postgres_db.endswith("_test"), "refusing to run against a non-test database"
    return settings


@pytest.fixture(scope="session")
async def database(settings: Settings) -> None:
    connection = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        database="postgres",
    )
    await connection.execute(f'DROP DATABASE IF EXISTS "{settings.postgres_db}" WITH (FORCE)')
    await connection.execute(f'CREATE DATABASE "{settings.postgres_db}"')
    await connection.close()
    migrate = await asyncio.create_subprocess_exec("alembic", "upgrade", "head")
    assert await migrate.wait() == 0


@pytest.fixture(scope="session")
async def running_app(settings: Settings, database: None) -> AsyncIterator[FastAPI]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def app(running_app: FastAPI, settings: Settings) -> AsyncIterator[FastAPI]:
    async with running_app.state.engine.begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE users, tenants, audit_events, instruments, import_runs,"
                " instrument_syncs, provider_sessions CASCADE"
            )
        )
    await running_app.state.redis.flushdb()
    yield running_app
    running_app.state.settings = settings


@dataclass
class Account:
    client: AsyncClient
    me: dict[str, Any]

    async def send(self, method: str, path: str, json: Any = None) -> Response:
        headers = {"X-CSRF-Token": self.me["csrf_token"], "Origin": ORIGIN}
        return await self.client.request(method, f"/api/v1{path}", json=json, headers=headers)


@pytest.fixture
async def new_client(app: FastAPI) -> AsyncIterator[Callable[[], AsyncClient]]:
    clients: list[AsyncClient] = []

    def make() -> AsyncClient:
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost:5173")
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


@pytest.fixture
def client(new_client: Callable[[], AsyncClient]) -> AsyncClient:
    return new_client()


@pytest.fixture
def register(new_client: Callable[[], AsyncClient]):  # type: ignore[no-untyped-def]
    async def do(email: str | None = None) -> Account:
        client = new_client()
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email or f"user-{uuid4().hex[:8]}@example.com",
                "display_name": "Test User",
                "password": PASSWORD,
            },
        )
        assert response.status_code == 201, response.text
        return Account(client, response.json())

    return do


@pytest.fixture
def execute(app: FastAPI):  # type: ignore[no-untyped-def]
    async def do(sql: str, **params: Any) -> list[Any]:
        async with app.state.engine.begin() as connection:
            result = await connection.execute(text(sql), params)
            return list(result.mappings()) if result.returns_rows else []

    return do

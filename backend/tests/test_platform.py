import asyncio
import json
import logging

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.db.models import Base
from app.main import create_app


async def test_health(client):
    assert (await client.get("/health/live")).json()["status"] == "ok"
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": "ok", "redis": "ok"}


async def test_redis_outage_is_reported_and_login_fails_closed(app, client):
    dead = Redis.from_url("redis://127.0.0.1:1", socket_connect_timeout=0.2)
    healthy, app.state.redis = app.state.redis, dead
    try:
        ready = await client.get("/health/ready")
        login = await client.post(
            "/api/v1/auth/login", json={"email": "a@example.com", "password": "x"}
        )
        live = await client.get("/health/live")
    finally:
        app.state.redis = healthy
        await dead.aclose()
    assert ready.status_code == 503
    assert ready.json()["checks"] == {"database": "ok", "redis": "unavailable"}
    assert login.status_code == 503
    assert live.status_code == 200


async def test_errors_share_one_shape_and_request_id(client):
    response = await client.get("/api/v1/nope", headers={"X-Request-ID": "trace-12345"})
    assert response.status_code == 404
    assert response.headers["x-request-id"] == "trace-12345"
    assert response.json()["error"]["request_id"] == "trace-12345"

    injected = await client.get("/health/live", headers={"X-Request-ID": "bad id{}"})
    assert injected.headers["x-request-id"] != "bad id{}"


async def test_unhandled_error_hides_internals(settings):
    app = create_app(settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
    assert "secret internals" not in response.text


def test_logs_redact_sensitive_fields():
    record = logging.makeLogRecord(
        {"msg": "x", "password": "p1", "nested": {"session_token": "p2", "ok": "kept"}}
    )
    line = JsonFormatter().format(record)
    assert "p1" not in line and "p2" not in line
    assert json.loads(line)["nested"]["ok"] == "kept"


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_unsafe_deployment_settings_refused(environment):
    base = {"environment": environment, "postgres_password": "x"}
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(**base, cookie_secure=False, allowed_origins=["https://app.example.com"])
    with pytest.raises(ValidationError, match="ALLOWED_ORIGINS"):
        Settings(**base, cookie_secure=True, allowed_origins=[])


async def test_api_docs_hidden_in_production(settings):
    app = create_app(
        settings.model_copy(update={"environment": "production", "cookie_secure": True})
    )
    assert app.openapi_url is None and app.docs_url is None


async def test_migrations_match_models(app):
    async with app.state.engine.connect() as connection:
        diff = await connection.run_sync(
            lambda c: compare_metadata(MigrationContext.configure(c), Base.metadata)
        )
    assert diff == []


async def test_migrations_downgrade_and_upgrade(app):
    for target in (["downgrade", "base"], ["upgrade", "head"]):
        process = await asyncio.create_subprocess_exec("alembic", *target)
        assert await process.wait() == 0

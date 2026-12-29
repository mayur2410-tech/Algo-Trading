import asyncio
import logging
from collections.abc import Awaitable

from fastapi import APIRouter, Request, Response
from sqlalchemy import text

from app.api.schemas import HealthOut

router = APIRouter(prefix="/health", tags=["health"])
logger = logging.getLogger(__name__)
CHECK_TIMEOUT_SECONDS = 2


async def _check(name: str, probe: Awaitable[object]) -> tuple[str, str]:
    try:
        await asyncio.wait_for(probe, CHECK_TIMEOUT_SECONDS)
    except Exception as exc:
        logger.warning("health_check_failed", extra={"check": name, "reason": type(exc).__name__})
        return name, "unavailable"
    return name, "ok"


@router.get("/live")
async def live() -> HealthOut:
    return HealthOut(status="ok")


@router.get("/ready")
async def ready(request: Request, response: Response) -> HealthOut:
    async def probe_database() -> None:
        async with request.app.state.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    checks = dict(
        await asyncio.gather(
            _check("database", probe_database()),
            _check("redis", request.app.state.redis.ping()),
        )
    )
    healthy = all(result == "ok" for result in checks.values())
    if not healthy:
        response.status_code = 503
    return HealthOut(status="ok" if healthy else "unavailable", checks=checks)

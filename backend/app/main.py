from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api import account, auth, health, market_data
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestMiddleware
from app.db.session import create_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = create_engine(settings)
        app.state.sessionmaker = async_sessionmaker(app.state.engine, expire_on_commit=False)
        app.state.redis = Redis.from_url(
            settings.redis_url.get_secret_value(),
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        yield
        await app.state.redis.aclose()
        await app.state.engine.dispose()

    show_docs = settings.environment in ("development", "test")
    app = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        openapi_url="/api/openapi.json" if show_docs else None,
        docs_url="/api/docs" if show_docs else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.add_middleware(RequestMiddleware, allowed_origins=settings.allowed_origins)
    register_error_handlers(app)

    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(auth.router)
    v1.include_router(account.router)
    v1.include_router(market_data.router)
    app.include_router(v1)
    app.include_router(health.router)
    return app

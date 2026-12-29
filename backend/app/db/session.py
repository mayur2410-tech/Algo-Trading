from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    # hide_parameters keeps bound values (emails, hashes) out of exception logs.
    return create_async_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)

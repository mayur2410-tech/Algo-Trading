from collections.abc import AsyncIterator, Callable
from typing import Annotated, cast

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.service import AuthService
from app.core import security
from app.core.config import Settings
from app.core.errors import CsrfFailed, Forbidden, NotAuthenticated
from app.core.middleware import SAFE_METHODS
from app.core.rate_limit import RateLimiter
from app.tenancy.context import Principal, Role


def get_app_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


def get_rate_limiter(request: Request) -> RateLimiter:
    return RateLimiter(request.app.state.redis)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DbDep = Annotated[AsyncSession, Depends(get_db)]
RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


ClientIp = Annotated[str, Depends(get_client_ip)]


async def get_principal(request: Request, db: DbDep, settings: SettingsDep) -> Principal:
    """Authenticate, and require the CSRF token on every state-changing request."""
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise NotAuthenticated()
    principal = await AuthService(db, settings).resolve(token)
    if request.method not in SAFE_METHODS and not security.csrf_matches(
        token, request.headers.get("x-csrf-token", "")
    ):
        raise CsrfFailed()
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require_role(*roles: Role) -> Callable[[Principal], Principal]:
    def check(principal: CurrentPrincipal) -> Principal:
        if principal.role not in roles:
            raise Forbidden()
        return principal

    return check


OwnerPrincipal = Annotated[Principal, Depends(require_role("owner"))]

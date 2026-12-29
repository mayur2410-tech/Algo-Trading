from fastapi import APIRouter, Request, Response

from app.api.deps import ClientIp, CurrentPrincipal, DbDep, RateLimiterDep, SettingsDep
from app.api.schemas import ConfigOut, LoginRequest, MeOut, RegisterRequest
from app.auth.service import AuthService
from app.core.config import Settings
from app.core.errors import RegistrationDisabled

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.get("/config")
async def public_config(settings: SettingsDep) -> ConfigOut:
    return ConfigOut(app_name=settings.app_name, registration_enabled=settings.registration_enabled)


@router.post("/register", status_code=201)
async def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    ip: ClientIp,
) -> MeOut:
    if not settings.registration_enabled:
        raise RegistrationDisabled()
    await limiter.hit(
        "register-ip",
        ip,
        limit=settings.register_max_per_ip,
        window_seconds=settings.register_window_seconds,
    )
    principal, token = await AuthService(db, settings).register(
        email=body.email,
        password=body.password.get_secret_value(),
        display_name=body.display_name,
        ip=ip,
        old_token=request.cookies.get(settings.session_cookie_name),
    )
    _set_cookie(response, token, settings)
    return MeOut.of(principal)


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    ip: ClientIp,
) -> MeOut:
    window = settings.login_window_seconds
    await limiter.hit(
        "login-ip", ip, limit=settings.login_max_attempts_per_ip, window_seconds=window
    )
    await limiter.hit(
        "login-account",
        body.email,
        limit=settings.login_max_attempts_per_account,
        window_seconds=window,
    )
    principal, token = await AuthService(db, settings).login(
        email=body.email,
        password=body.password.get_secret_value(),
        ip=ip,
        old_token=request.cookies.get(settings.session_cookie_name),
    )
    await limiter.clear("login-account", body.email)
    _set_cookie(response, token, settings)
    return MeOut.of(principal)


@router.post("/logout", status_code=204)
async def logout(
    principal: CurrentPrincipal,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
    ip: ClientIp,
) -> None:
    await AuthService(db, settings).logout(principal, ip=ip)
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )

"""Registration, sign-in, session lookup and sign-out."""

from datetime import UTC, datetime, timedelta
from typing import cast

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record_event
from app.core import security
from app.core.config import Settings
from app.core.errors import EmailTaken, InvalidCredentials, NotAuthenticated, SessionExpired
from app.db.models import AuthSession, Preference, Tenant, TenantMembership, User
from app.tenancy.context import Principal, Role
from app.tenancy.preferences import DEFAULTS


def _principal(
    user: User, tenant: Tenant, role: str, session: AuthSession, token: str
) -> Principal:
    return Principal(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        role=cast(Role, role),
        session_id=session.id,
        session_expires_at=session.expires_at,
        csrf_token=security.csrf_token_for(token),
    )


class AuthService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self._db = db
        self._ttl = timedelta(hours=settings.session_ttl_hours)

    async def register(
        self, *, email: str, password: str, display_name: str, ip: str | None, old_token: str | None
    ) -> tuple[Principal, str]:
        user = User(
            email=email,
            display_name=display_name,
            password_hash=await security.hash_password(password),
        )
        tenant = Tenant(name="Personal workspace")
        self._db.add_all([user, tenant])
        try:
            await self._db.flush()
        except IntegrityError as exc:
            await self._db.rollback()
            raise EmailTaken() from exc
        self._db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await self._db.flush()
        self._db.add_all(
            Preference(tenant_id=tenant.id, user_id=user.id, key=key, value=value)
            for key, value in DEFAULTS.items()
        )
        session, token = await self._start_session(user, tenant, old_token)
        record_event(self._db, "auth.registered", ip=ip, tenant_id=tenant.id, user_id=user.id)
        await self._db.commit()
        return _principal(user, tenant, "owner", session, token), token

    async def login(
        self, *, email: str, password: str, ip: str | None, old_token: str | None
    ) -> tuple[Principal, str]:
        user = await self._db.scalar(select(User).where(User.email == email))
        password_ok = await security.verify_password(user.password_hash if user else None, password)
        membership = None
        if user is not None and password_ok and user.is_active:
            membership = (
                await self._db.execute(
                    select(Tenant, TenantMembership.role)
                    .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
                    .where(TenantMembership.user_id == user.id)
                    .order_by(TenantMembership.created_at)
                    .limit(1)
                )
            ).first()
        if user is None or membership is None:
            record_event(self._db, "auth.login_failed", ip=ip, user_id=user.id if user else None)
            await self._db.commit()
            raise InvalidCredentials()

        tenant, role = membership
        if security.needs_rehash(user.password_hash):
            user.password_hash = await security.hash_password(password)
        session, token = await self._start_session(user, tenant, old_token)
        record_event(self._db, "auth.logged_in", ip=ip, tenant_id=tenant.id, user_id=user.id)
        await self._db.commit()
        return _principal(user, tenant, role, session, token), token

    async def _start_session(
        self, user: User, tenant: Tenant, old_token: str | None
    ) -> tuple[AuthSession, str]:
        """Always issue a fresh token; retire the browser's previous one and expired rows."""
        now = datetime.now(UTC)
        await self._db.execute(
            delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at <= now)
        )
        if old_token:
            await self._db.execute(
                delete(AuthSession).where(AuthSession.token_hash == security.hash_token(old_token))
            )
        token = security.new_session_token()
        session = AuthSession(
            token_hash=security.hash_token(token),
            user_id=user.id,
            tenant_id=tenant.id,
            expires_at=now + self._ttl,
        )
        self._db.add(session)
        await self._db.flush()
        return session, token

    async def resolve(self, token: str) -> Principal:
        """Membership and role are re-read on every request, so revocation is immediate."""
        row = (
            await self._db.execute(
                select(User, Tenant, TenantMembership.role, AuthSession)
                .select_from(AuthSession)
                .join(User, User.id == AuthSession.user_id)
                .join(Tenant, Tenant.id == AuthSession.tenant_id)
                .join(
                    TenantMembership,
                    (TenantMembership.tenant_id == AuthSession.tenant_id)
                    & (TenantMembership.user_id == AuthSession.user_id),
                )
                .where(AuthSession.token_hash == security.hash_token(token))
            )
        ).first()
        if row is None:
            raise NotAuthenticated()
        user, tenant, role, session = row
        if not user.is_active:
            raise NotAuthenticated()
        if session.expires_at <= datetime.now(UTC):
            raise SessionExpired()
        return _principal(user, tenant, role, session, token)

    async def logout(self, principal: Principal, *, ip: str | None) -> None:
        await self._db.execute(delete(AuthSession).where(AuthSession.id == principal.session_id))
        record_event(
            self._db,
            "auth.logged_out",
            ip=ip,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
        )
        await self._db.commit()

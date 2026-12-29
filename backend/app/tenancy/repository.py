"""Tenant-scoped data access. Routes use these instead of querying owned tables directly."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.db.models import Preference, Tenant, TenantMembership, User
from app.tenancy.context import Principal


class PreferenceRepository:
    def __init__(self, db: AsyncSession, principal: Principal) -> None:
        self._db = db
        self._owned = select(Preference).where(
            Preference.tenant_id == principal.tenant_id,
            Preference.user_id == principal.user_id,
        )

    async def list(self) -> Sequence[Preference]:
        return (await self._db.scalars(self._owned.order_by(Preference.key))).all()

    async def get(self, preference_id: UUID) -> Preference:
        found = await self._db.scalar(self._owned.where(Preference.id == preference_id))
        if found is None:  # Same answer whether it is missing or someone else's.
            raise NotFound()
        return found


class TenantRepository:
    def __init__(self, db: AsyncSession, principal: Principal) -> None:
        self._db = db
        self._tenant_id = principal.tenant_id

    async def current(self) -> Tenant:
        tenant = await self._db.get(Tenant, self._tenant_id)
        if tenant is None:
            raise NotFound()
        return tenant

    async def members(self) -> Sequence[tuple[User, str]]:
        rows = await self._db.execute(
            select(User, TenantMembership.role)
            .join(TenantMembership, TenantMembership.user_id == User.id)
            .where(TenantMembership.tenant_id == self._tenant_id)
            .order_by(TenantMembership.created_at)
        )
        return [(user, role) for user, role in rows]

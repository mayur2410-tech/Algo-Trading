"""The signed-in user, their tenant and their preferences."""

from dataclasses import replace
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import update

from app.api.deps import ClientIp, CurrentPrincipal, DbDep, OwnerPrincipal
from app.api.schemas import (
    MemberOut,
    MeOut,
    PreferenceOut,
    PreferenceUpdate,
    ProfileUpdate,
    TenantOut,
    TenantUpdate,
)
from app.audit import record_event
from app.core.errors import AppError
from app.db.models import User
from app.tenancy import preferences
from app.tenancy.repository import PreferenceRepository, TenantRepository

router = APIRouter()


class InvalidPreference(AppError):
    status_code = 422
    code = "invalid_preference"
    message = "That value is not allowed for this preference."


@router.get("/me", tags=["account"])
async def get_me(principal: CurrentPrincipal) -> MeOut:
    return MeOut.of(principal)


@router.patch("/me", tags=["account"])
async def update_me(body: ProfileUpdate, principal: CurrentPrincipal, db: DbDep) -> MeOut:
    await db.execute(
        update(User).where(User.id == principal.user_id).values(display_name=body.display_name)
    )
    await db.commit()
    return MeOut.of(replace(principal, display_name=body.display_name))


@router.patch("/tenants/current", tags=["tenants"])
async def rename_tenant(
    body: TenantUpdate, principal: OwnerPrincipal, db: DbDep, ip: ClientIp
) -> TenantOut:
    tenant = await TenantRepository(db, principal).current()
    tenant.name = body.name
    record_event(
        db, "tenant.renamed", ip=ip, tenant_id=principal.tenant_id, user_id=principal.user_id
    )
    await db.commit()
    return TenantOut(id=tenant.id, name=tenant.name)


@router.get("/tenants/current/members", tags=["tenants"])
async def list_members(principal: OwnerPrincipal, db: DbDep) -> list[MemberOut]:
    return [
        MemberOut(id=user.id, email=user.email, display_name=user.display_name, role=role)
        for user, role in await TenantRepository(db, principal).members()
    ]


@router.get("/preferences", tags=["preferences"])
async def list_preferences(principal: CurrentPrincipal, db: DbDep) -> list[PreferenceOut]:
    found = await PreferenceRepository(db, principal).list()
    return [PreferenceOut.model_validate(item) for item in found]


@router.get("/preferences/{preference_id}", tags=["preferences"])
async def get_preference(
    preference_id: UUID, principal: CurrentPrincipal, db: DbDep
) -> PreferenceOut:
    found = await PreferenceRepository(db, principal).get(preference_id)
    return PreferenceOut.model_validate(found)


@router.patch("/preferences/{preference_id}", tags=["preferences"])
async def update_preference(
    preference_id: UUID, body: PreferenceUpdate, principal: CurrentPrincipal, db: DbDep
) -> PreferenceOut:
    preference = await PreferenceRepository(db, principal).get(preference_id)
    if not preferences.is_valid(preference.key, body.value):
        raise InvalidPreference()
    preference.value = body.value
    result = PreferenceOut(id=preference.id, key=preference.key, value=body.value)
    await db.commit()
    return result

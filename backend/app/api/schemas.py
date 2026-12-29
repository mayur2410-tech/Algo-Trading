import unicodedata
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
)

from app.tenancy.context import Principal, Role


def _clean_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Must not be blank")
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError("Must not contain control characters")
    return value


Name = Annotated[str, Field(max_length=80), AfterValidator(_clean_name)]
Email = Annotated[
    EmailStr,
    BeforeValidator(lambda v: v.strip().lower() if isinstance(v, str) else v),
    AfterValidator(str.lower),
    Field(max_length=320),
]


class Request(BaseModel):
    # Unknown fields (a smuggled tenant_id, for example) are rejected, not ignored.
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(Request):
    email: Email
    display_name: Name
    password: SecretStr = Field(min_length=12, max_length=128)


class LoginRequest(Request):
    email: Email
    password: SecretStr = Field(min_length=1, max_length=128)


class ProfileUpdate(Request):
    display_name: Name


class TenantUpdate(Request):
    name: Name


class PreferenceUpdate(Request):
    value: str = Field(max_length=80)


class UserOut(BaseModel):
    id: UUID
    email: str
    display_name: str


class TenantOut(BaseModel):
    id: UUID
    name: str


class MeOut(BaseModel):
    user: UserOut
    tenant: TenantOut
    role: Role
    session_expires_at: datetime
    csrf_token: str

    @classmethod
    def of(cls, p: Principal) -> "MeOut":
        return cls(
            user=UserOut(id=p.user_id, email=p.email, display_name=p.display_name),
            tenant=TenantOut(id=p.tenant_id, name=p.tenant_name),
            role=p.role,
            session_expires_at=p.session_expires_at,
            csrf_token=p.csrf_token,
        )


class MemberOut(UserOut):
    role: str


class PreferenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key: str
    value: str


class ConfigOut(BaseModel):
    app_name: str
    registration_enabled: bool


class HealthOut(BaseModel):
    status: str
    checks: dict[str, str] = {}

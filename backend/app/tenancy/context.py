from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

Role = Literal["owner", "member"]


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is calling, resolved from the server-side session. Never built from client input."""

    user_id: UUID
    email: str
    display_name: str
    tenant_id: UUID
    tenant_name: str
    role: Role
    session_id: UUID
    session_expires_at: datetime
    csrf_token: str

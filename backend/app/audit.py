from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_var
from app.db.models import AuditEvent


def record_event(
    db: AsyncSession,
    event: str,
    *,
    ip: str | None,
    tenant_id: UUID | None = None,
    user_id: UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit row to the caller's transaction. Never pass secrets in details."""
    db.add(
        AuditEvent(
            event=event,
            ip_address=ip,
            tenant_id=tenant_id,
            user_id=user_id,
            request_id=request_id_var.get(),
            details=details or {},
        )
    )

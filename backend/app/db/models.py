"""Tables for identity, tenancy, sessions, preferences, audit and shared market data."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {datetime: DateTime(timezone=True)}  # noqa: RUF012


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TenantMembership(Base):
    __tablename__ = "tenant_memberships"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'member')", name="role_known"),
        Index(None, "user_id"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


def _membership_fk() -> ForeignKeyConstraint:
    """Rows can only exist for a real member, and disappear with the membership."""
    return ForeignKeyConstraint(
        ["tenant_id", "user_id"],
        ["tenant_memberships.tenant_id", "tenant_memberships.user_id"],
        ondelete="CASCADE",
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (_membership_fk(), Index(None, "user_id"), Index(None, "expires_at"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    tenant_id: Mapped[UUID]
    user_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


class Preference(Base):
    __tablename__ = "preferences"
    __table_args__ = (_membership_fk(), UniqueConstraint("tenant_id", "user_id", "key"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID]
    user_id: Mapped[UUID]
    key: Mapped[str] = mapped_column(String(40))
    value: Mapped[str] = mapped_column(String(80))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index(None, "tenant_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # SET NULL: audit history outlives the user or tenant it describes.
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id", ondelete="SET NULL"))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    event: Mapped[str] = mapped_column(String(60))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    request_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# Market data is shared by all tenants and holds nothing tenant-specific. The API only reads
# it; the import command is the only writer.


class InstrumentRow(Base):
    __tablename__ = "instruments"
    __table_args__ = (
        # A symbol can be reused after the earlier instrument is gone.
        Index(
            "uq_instruments_active_symbol",
            "source",
            "exchange",
            "symbol",
            unique=True,
            postgresql_where=text("active"),
        ),
        UniqueConstraint("source", "provider_token"),
        CheckConstraint("tick_size > 0 AND lot_size >= 1", name="sizes_positive"),
    )

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    source: Mapped[str] = mapped_column(String(80))
    exchange: Mapped[str] = mapped_column(String(16))
    symbol: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(80))
    tick_size: Mapped[Decimal] = mapped_column(Numeric)
    lot_size: Mapped[int]
    closing_auction: Mapped[bool]
    provider_token: Mapped[str | None] = mapped_column(String(20))  # the provider's own ID
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    followed: Mapped[bool] = mapped_column(default=False, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class _MinuteValues:
    """Prices have no fixed scale, so the database never rounds what a provider sent."""

    open: Mapped[Decimal] = mapped_column(Numeric)
    high: Mapped[Decimal] = mapped_column(Numeric)
    low: Mapped[Decimal] = mapped_column(Numeric)
    close: Mapped[Decimal] = mapped_column(Numeric)
    volume: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16))


class CandleRow(_MinuteValues, Base):
    """The current version of each settled 1-minute candle."""

    __tablename__ = "candles"
    __table_args__ = (
        CheckConstraint(
            "low > 0 AND low <= least(open, close) AND high >= greatest(open, close)",
            name="range_possible",
        ),
        CheckConstraint("volume >= 0", name="volume_not_negative"),
        CheckConstraint(
            "(status = 'final' AND revision = 1) OR (status = 'corrected' AND revision > 1)",
            name="settled",
        ),
    )

    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    open_time: Mapped[datetime] = mapped_column(primary_key=True)
    revision: Mapped[int]
    stored_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ReplacedCandleRow(_MinuteValues, Base):
    """Earlier versions, kept so that a past result can be explained."""

    __tablename__ = "replaced_candles"

    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    open_time: Mapped[datetime] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    stored_at: Mapped[datetime]
    replaced_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ImportRun(Base):
    __tablename__ = "import_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="status_known"),
        Index(None, "source", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source: Mapped[str] = mapped_column(String(80))
    first_day: Mapped[date]
    last_day: Mapped[date]
    status: Mapped[str] = mapped_column(String(16), default="running")
    error: Mapped[str | None] = mapped_column(String(80))
    days: Mapped[int] = mapped_column(default=0)
    inserted: Mapped[int] = mapped_column(default=0)
    corrected: Mapped[int] = mapped_column(default=0)
    unchanged: Mapped[int] = mapped_column(default=0)
    rejected: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class ImportDay(Base):
    """What was asked for, so "never imported" and "provider had nothing" stay different."""

    __tablename__ = "import_days"

    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("import_runs.id"))
    covered_until: Mapped[datetime]  # every minute opening before this was requested
    missing: Mapped[int]
    # Minutes for which the provider gave two different values under one revision.
    conflicts: Mapped[list[datetime]] = mapped_column(ARRAY(DateTime(timezone=True)))
    calendar_version: Mapped[str] = mapped_column(String(80))
    checked_at: Mapped[datetime] = mapped_column(server_default=func.now())


class InstrumentSync(Base):
    __tablename__ = "instrument_syncs"
    __table_args__ = (Index(None, "source", "synced_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source: Mapped[str] = mapped_column(String(80))
    synced_at: Mapped[datetime] = mapped_column(server_default=func.now())
    file_sha256: Mapped[str] = mapped_column(String(64))
    total: Mapped[int]
    added: Mapped[int]
    changed: Mapped[int]
    gone: Mapped[int]


class ProviderSession(Base):
    """The owner's login at a data provider. The web API does not hold the key to read it."""

    __tablename__ = "provider_sessions"

    source: Mapped[str] = mapped_column(String(80), primary_key=True)
    encrypted_tokens: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

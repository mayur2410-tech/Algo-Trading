"""Environment configuration. Every setting is read once, at startup."""

from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    app_name: str = "Algo Platform"
    environment: Literal["development", "test", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "algo"
    postgres_password: SecretStr
    postgres_db: str = "algo"
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")

    allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    session_cookie_name: str = "algo_session"
    session_ttl_hours: int = Field(default=12, ge=1, le=168)
    cookie_secure: bool = True
    registration_enabled: bool = True

    login_max_attempts_per_account: int = Field(default=10, ge=1)
    login_max_attempts_per_ip: int = Field(default=50, ge=1)
    login_window_seconds: int = Field(default=900, ge=1)
    register_max_per_ip: int = Field(default=20, ge=1)
    register_window_seconds: int = Field(default=3600, ge=1)

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def require_safe_deployment(self) -> Self:
        if self.environment in ("staging", "production"):
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in staging and production")
            if not self.allowed_origins:
                raise ValueError("ALLOWED_ORIGINS must be set in staging and production")
        return self

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()

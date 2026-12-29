"""Credentials and switches, read only by the Angel One command, never by the web API."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AngelOneSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ANGEL_ONE_", extra="ignore", hide_input_in_errors=True
    )

    # Off until the owner approves contacting Angel One with real credentials.
    live_enabled: bool = False
    api_key: SecretStr = Field(min_length=1)
    client_code: SecretStr = Field(min_length=1)
    encryption_key: SecretStr = Field(min_length=1)
    # The documentation requires these headers. We send what the owner configures.
    local_ip: str = Field(min_length=1)
    public_ip: str = Field(min_length=1)
    mac_address: str = Field(min_length=1)

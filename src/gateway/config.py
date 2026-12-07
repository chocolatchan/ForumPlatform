"""API Gateway configuration."""

from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from src.common.config import parse_csv_or_json_list


class GatewaySettings(BaseSettings):
    """Configuration settings for API Gateway."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "development"
    debug: bool = False
    port: int = Field(default=8000)
    service_name: str = "api-gateway"
    log_level: str = "INFO"

    # Upstream microservice base URLs
    user_service_url: str = Field(default="http://localhost:8001")
    content_service_url: str = Field(default="http://localhost:8002")
    interaction_service_url: str = Field(default="http://localhost:8003")
    moderation_service_url: str = Field(default="http://localhost:8004")
    notification_service_url: str = Field(default="http://localhost:8005")
    search_service_url: str = Field(default="http://localhost:8006")

    # Timeouts
    connect_timeout_seconds: float = Field(default=5.0)
    request_timeout_seconds: float = Field(default=30.0)

    # Hybrid JWT/BFF auth boundary (ADR-017)
    auth_mode: str = Field(
        default="hybrid",
        description="cookie: pass through; hybrid/jwt: verify Bearer access tokens.",
    )
    redis_url: str = Field(
        default="",
        description="Redis URL for the access-token denylist; empty uses in-process state.",
    )
    trusted_proxies: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1", "::1"],
        description="Trusted peers allowed to supply X-Forwarded-For to the Gateway.",
    )
    internal_service_secret: str = Field(
        default="",
        description="Shared internal key forwarded with Gateway-asserted identity.",
    )
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        description="Explicit browser origins allowed to call the public API.",
    )

    @field_validator("trusted_proxies", "cors_allowed_origins", mode="before")
    @classmethod
    def _parse_string_lists(cls, value: object) -> list[str]:
        return parse_csv_or_json_list(value)

    rate_limit_per_minute: int = Field(
        default=0,
        ge=0,
        description="Per-IP request budget at the Gateway; 0 disables the Gateway limiter.",
    )
    jwt_algorithm: str = Field(default="EdDSA")
    jwt_issuer: str = Field(default="forumplatform")
    jwt_audience: str = Field(default="forum-api")
    jwt_access_ttl_seconds: int = Field(default=600, ge=30, le=3600)
    jwt_internal_ttl_seconds: int = Field(default=60, ge=5, le=600)
    jwt_leeway_seconds: int = Field(default=30, ge=0, le=300)
    jwt_private_key: str = Field(default="")
    jwt_public_key: str = Field(default="")
    jwt_private_key_file: str = Field(default="")
    jwt_public_key_file: str = Field(default="")
    jwt_key_id: str = Field(default="dev-key-1")


gateway_settings = GatewaySettings()

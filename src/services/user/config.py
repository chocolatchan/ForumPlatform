from typing import Literal, Self

from pydantic import Field, model_validator

from src.common.config import BaseServiceSettings
from src.common.email.config import validate_email_configuration


class UserSettings(BaseServiceSettings):
    """Configuration settings for User Service."""

    service_name: str = "user-service"
    port: int = Field(default=8001)

    database_url: str = Field(
        default="postgresql+asyncpg://forum_admin:forum_dev_password@localhost:5432/forum_users"
    )

    # Auth specific
    session_cookie_name: str = "forum_session"
    session_cookie_secure: bool | None = Field(
        default=None,
        description="Explicit override for Secure cookie flag. If None, enabled in staging and production.",
    )
    session_idle_timeout_seconds: int = 14400
    session_absolute_timeout_seconds: int = 86400
    csrf_secret: str = "default-dev-csrf-secret"
    enable_test_endpoints: bool = Field(
        default=False,
        description=(
            "Expose development/test-only HTTP hooks. Must remain false outside "
            "an explicit development or test environment."
        ),
    )

    # Hybrid JWT/BFF rollout (ADR-017)
    auth_mode: Literal["cookie", "hybrid", "jwt"] = Field(
        default="hybrid",
        description=(
            "cookie: opaque session only; hybrid: cookie + access token; "
            "jwt: access token primary. Cookie fallback stays available in hybrid."
        ),
    )
    jwt_refresh_grace_seconds: int = Field(
        default=30,
        ge=0,
        le=300,
        description=(
            "Window during which a rotated refresh token is still accepted, so "
            "concurrent tabs do not log the user out. Reuse after this window "
            "revokes the session family."
        ),
    )
    redis_url: str = Field(
        default="",
        description=(
            "Redis URL for the access-token denylist. When empty (development/test), "
            "an in-process denylist is used."
        ),
    )

    # Rate Limiting Settings
    rate_limit_register_max: int = Field(
        default=10, description="Max register attempts per minute per IP"
    )
    rate_limit_login_max: int = Field(
        default=10, description="Max login attempts per minute per IP"
    )
    rate_limit_refresh_max: int = Field(
        default=30, description="Max token refresh attempts per minute per IP"
    )
    rate_limit_verify_otp_max: int = Field(
        default=15, description="Max verify attempts per minute per IP"
    )
    rate_limit_resend_otp_max: int = Field(
        default=5, description="Max resend attempts per minute per IP"
    )
    rate_limit_recovery_request_max: int = Field(
        default=5, description="Max recovery requests per minute per IP"
    )
    rate_limit_recovery_verify_max: int = Field(
        default=10, description="Max recovery verify attempts per minute per IP"
    )
    rate_limit_recovery_reset_max: int = Field(
        default=5, description="Max recovery reset attempts per minute per IP"
    )
    rate_limit_window_seconds: int = Field(
        default=60, description="Sliding window duration in seconds"
    )

    # Email & SMTP Delivery (Task 006.5)
    smtp_host: str = Field(default="localhost")
    smtp_port: int = Field(default=1025)
    smtp_user: str = Field(default="")
    smtp_password: str = Field(default="")
    smtp_use_tls: bool = Field(
        default=False, description="Use direct SSL/TLS for SMTP connection (e.g. port 465)"
    )
    smtp_starttls: bool = Field(
        default=False, description="Issue STARTTLS command for SMTP connection (e.g. port 587)"
    )
    email_from: str = Field(default="noreply@forumplatform.local")
    email_delivery_backend: str = Field(
        default="memory",
        description="Delivery backend: 'smtp' for the shared transport or 'memory' for unit tests",
    )

    def is_cookie_secure(self) -> bool:
        """Determine whether session cookies must be marked with Secure attribute.

        Defaults to True in staging and production, or follows explicit session_cookie_secure override.
        """
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return self.environment in ("staging", "production")

    @property
    def test_endpoints_enabled(self) -> bool:
        """Return whether test-only HTTP hooks may be served.

        The hooks require an explicitly configured development or test
        environment. A missing environment falls back to the development
        default for ordinary settings, but deliberately does not enable the
        hooks. Unknown or non-development/test values also fail closed.
        """
        return (
            self.enable_test_endpoints
            and "environment" in self.model_fields_set
            and self.environment in ("development", "test")
        )

    @model_validator(mode="after")
    def validate_production_security(self) -> "Self":
        """Enforce strict secret safety in production environment."""
        if self.environment == "production":
            insecure_defaults = {
                "default-dev-csrf-secret",
                "replace-with-random-csrf-secret-key",
            }
            if (
                not self.csrf_secret
                or self.csrf_secret in insecure_defaults
                or len(self.csrf_secret) < 32
            ):
                raise ValueError(
                    "Production requires a non-default, cryptographically secure CSRF_SECRET of at least 32 characters."
                )
        validate_email_configuration(
            environment=self.environment,
            environment_explicit="environment" in self.model_fields_set,
            backend=self.email_delivery_backend,
            smtp_host=self.smtp_host,
            smtp_port=self.smtp_port,
            smtp_use_tls=self.smtp_use_tls,
            smtp_starttls=self.smtp_starttls,
            smtp_user=self.smtp_user,
            smtp_password=self.smtp_password,
        )
        return self


user_settings = UserSettings()

"""Gateway authentication boundary for hybrid JWT/BFF access tokens.

The Gateway is the only public entry point.  When a client presents a Bearer
access token it is verified locally (signature, claims, expiry) and checked
against the shared revocation denylist.  The original token is never forwarded
into the service network: instead the Gateway asserts the verified identity with
an internal token and forwarded identity headers protected by the internal
service key.

Requests without a Bearer token keep the opaque-cookie path used during the
hybrid transition.  Public auth endpoints ignore any stale token so login,
registration and refresh never fail because an old access token is still held by
the browser.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from fastapi import Request

from src.common.jwt_auth import (
    JWTConfig,
    JWTConfigurationError,
    JWTError,
    TokenExpiredError,
    TokenInvalidError,
    build_jwt_config,
    sign_internal_token,
    verify_access_token,
)
from src.common.metrics import MetricsRegistry
from src.common.token_denylist import TokenDenylist
from src.gateway.config import GatewaySettings

logger = logging.getLogger(__name__)

# Routes that must work without a valid access token.  A browser that reloads
# the page still has a stale token in memory?  No: tokens live in memory only,
# but refresh must remain reachable even if a token was revoked meanwhile.
PUBLIC_PREFIXES = (
    "auth/csrf",
    "auth/register",
    "auth/login",
    "auth/refresh",
    "auth/recovery",
)
PUBLIC_EXACT = {
    "auth/session",
}

# Audience asserted for each downstream service.  Phase 5 services verify this
# claim so an internal token minted for one service cannot be replayed at
# another.
SERVICE_AUDIENCES = {
    "user": "forum-user",
    "content": "forum-content",
    "interaction": "forum-interaction",
    "moderation": "forum-moderation",
    "notification": "forum-notification",
    "search": "forum-search",
}


@dataclass(frozen=True)
class GatewayIdentity:
    """Verified identity extracted from an access token."""

    user_id: str
    username: str
    role: str
    session_id: str


class GatewayAuthError(Exception):
    """Authentication failure that should be returned to the client as-is."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def is_public_path(path: str) -> bool:
    """Return whether ``path`` is an unauthenticated entry point."""
    clean = path.lstrip("/")
    if clean in PUBLIC_EXACT:
        return True
    return any(clean == prefix or clean.startswith(f"{prefix}/") for prefix in PUBLIC_PREFIXES)


class GatewayAuthenticator:
    """Verify access tokens and build the identity headers for an upstream."""

    def __init__(
        self,
        settings: GatewaySettings,
        metrics: MetricsRegistry,
        *,
        denylist: TokenDenylist | None = None,
        jwt_config: JWTConfig | None = None,
    ) -> None:
        self.settings = settings
        self.metrics = metrics
        self.denylist = denylist or TokenDenylist(settings.redis_url)
        self._jwt_config = jwt_config

    @property
    def jwt_config(self) -> JWTConfig:
        """Build the JWT configuration lazily so imports stay side-effect free."""
        if self._jwt_config is None:
            self._jwt_config = build_jwt_config(self.settings, require_private_key=True)
        return self._jwt_config

    async def close(self) -> None:
        await self.denylist.close()

    def _record_failure(self, reason: str) -> None:
        self.metrics.inc_counter(
            "jwt_verify_failure",
            labels={"reason": reason},
            desc="Access tokens rejected by the Gateway",
        )

    async def upstream_headers(self, request: Request, service_name: str) -> dict[str, str]:
        """Return identity headers to inject for ``request``.

        No Bearer token returns an empty mapping so the request continues on the
        cookie fallback path.  An invalid Bearer token is rejected instead of
        silently falling back, otherwise a revoked token could still act through
        a valid cookie.
        """
        if self.settings.auth_mode == "cookie":
            return {}

        authorization = request.headers.get("authorization")
        if not authorization:
            return {}

        scheme, _, raw_token = authorization.partition(" ")
        token = raw_token.strip()
        if scheme.lower() != "bearer" or not token:
            self._record_failure("malformed")
            raise GatewayAuthError(
                401, "TOKEN_INVALID", "Authorization header must use the Bearer scheme."
            )

        try:
            claims = verify_access_token(token, self.jwt_config)
        except TokenExpiredError as exc:
            self._record_failure("expired")
            raise GatewayAuthError(401, "TOKEN_EXPIRED", "Access token has expired.") from exc
        except (TokenInvalidError, JWTError) as exc:
            self._record_failure("invalid")
            raise GatewayAuthError(401, "TOKEN_INVALID", "Access token is invalid.") from exc
        except JWTConfigurationError as exc:
            logger.error("Gateway JWT configuration is unusable: %s", exc)
            raise GatewayAuthError(
                503, "AUTH_UNAVAILABLE", "Gateway authentication is not configured."
            ) from exc

        if await self.denylist.is_revoked(claims.session_id):
            self.metrics.inc_counter(
                "jwt_denylist_hit",
                desc="Access tokens rejected because their session was revoked",
            )
            self._record_failure("revoked")
            raise GatewayAuthError(401, "TOKEN_REVOKED", "Access token has been revoked.")

        self.metrics.inc_counter(
            "jwt_verify_success",
            desc="Access tokens accepted by the Gateway",
        )

        audience = SERVICE_AUDIENCES.get(service_name, f"forum-{service_name}")
        try:
            internal_token = sign_internal_token(
                user_id=claims.user_id,
                username=claims.username,
                role=claims.role,
                session_id=claims.session_id,
                audience=audience,
                config=self.jwt_config,
            )
        except JWTConfigurationError as exc:  # pragma: no cover - startup misconfiguration
            raise GatewayAuthError(
                503, "AUTH_UNAVAILABLE", "Gateway cannot mint internal tokens."
            ) from exc

        self.metrics.inc_counter(
            "internal_token_mint_total",
            labels={"service": service_name},
            desc="Internal service tokens minted by the Gateway",
        )

        headers = {
            "X-Internal-Token": internal_token,
            # JWT claims are parsed into UUID objects; HTTP header values must
            # be text. Keep the canonical UUID representation used downstream.
            "X-Forwarded-User-ID": str(claims.user_id),
            "X-Forwarded-Username": claims.username,
            "X-Forwarded-Role": claims.role,
        }
        # Downstream services still use the shared internal key during the
        # Phase 4/5 transition.  Phase 5 switches them to the internal JWT.
        if self.settings.internal_service_secret:
            headers["X-Internal-Service-Key"] = self.settings.internal_service_secret
        return headers

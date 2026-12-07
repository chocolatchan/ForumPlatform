"""Internal JWT verification shared by downstream services (ADR-017, Phase 5).

The API Gateway verifies the browser access token and mints a short-lived
internal token whose ``aud`` is the target service.  Downstream services verify
that token with the public key only; they never need the signing key and never
trust raw identity headers unless an operator explicitly re-enables the legacy
transition flag.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException, Request, status

from src.common.jwt_auth import (
    JWTConfig,
    JWTConfigurationError,
    JWTError,
    build_jwt_config,
    verify_internal_token,
)

INTERNAL_TOKEN_HEADER = "X-Internal-Token"

_CONFIG_CACHE: dict[int, JWTConfig] = {}


class ServiceAuthSettings(Protocol):
    """Settings needed to verify Gateway-issued internal tokens."""

    jwt_algorithm: str
    jwt_issuer: str
    jwt_audience: str
    jwt_access_ttl_seconds: int
    jwt_internal_ttl_seconds: int
    jwt_leeway_seconds: int
    jwt_private_key: str
    jwt_public_key: str
    jwt_private_key_file: str
    jwt_public_key_file: str
    jwt_key_id: str
    environment: str


@dataclass(frozen=True)
class InternalIdentity:
    """Identity proven by a valid internal token for this service."""

    user_id: uuid.UUID
    username: str
    role: str
    session_id: str


def get_verification_config(settings: ServiceAuthSettings) -> JWTConfig:
    """Return a cached verification-only JWT config for ``settings``."""
    key = id(settings)
    config = _CONFIG_CACHE.get(key)
    if config is None:
        config = build_jwt_config(settings, require_private_key=False)
        _CONFIG_CACHE[key] = config
    return config


def clear_verification_config_cache() -> None:
    """Drop cached configs (tests/reloads only)."""
    _CONFIG_CACHE.clear()


def resolve_internal_identity(
    request: Request,
    settings: ServiceAuthSettings,
    expected_audience: str,
) -> InternalIdentity | None:
    """Verify ``X-Internal-Token`` and return its identity.

    A missing header returns ``None`` so the caller can use the cookie fallback.
    A present but invalid token is rejected immediately: falling back to a still
    valid cookie would let a revoked access token keep acting during the hybrid
    transition.
    """
    token = request.headers.get(INTERNAL_TOKEN_HEADER)
    if not token:
        return None

    try:
        claims = verify_internal_token(
            token,
            get_verification_config(settings),
            expected_audience=expected_audience,
        )
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid internal token ({exc.code}).",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except JWTConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Internal token verification is not configured.",
        ) from exc

    return InternalIdentity(
        user_id=claims.user_id,
        username=claims.username,
        role=claims.role,
        session_id=claims.session_id,
    )


def internal_token_present(request: Request) -> bool:
    """Return whether the request carries an internal token header."""
    return bool(request.headers.get(INTERNAL_TOKEN_HEADER))


__all__ = [
    "INTERNAL_TOKEN_HEADER",
    "InternalIdentity",
    "ServiceAuthSettings",
    "clear_verification_config_cache",
    "get_verification_config",
    "internal_token_present",
    "resolve_internal_identity",
]

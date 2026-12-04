"""Resolve gateway-forwarded identity only behind an explicit trust boundary."""

import uuid
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException, Request, status

from src.common.internal_auth import verify_internal_service_request


class ForwardedIdentitySettings(Protocol):
    """Settings required to trust and verify forwarded identity headers."""

    trust_forwarded_identity: bool
    internal_service_secret: str
    internal_service_auth_bypass: bool


@dataclass(frozen=True)
class ForwardedIdentity:
    """Identity asserted by the API Gateway for an already-authenticated request."""

    user_id: uuid.UUID
    username: str
    role: str


def resolve_forwarded_identity(
    request: Request,
    settings: ForwardedIdentitySettings,
) -> ForwardedIdentity | None:
    """Return forwarded identity only when trust is enabled and proven.

    Forwarded identity headers are an internal contract between the API Gateway
    and downstream services.  They are ignored by default.  When
    ``TRUST_FORWARDED_IDENTITY`` is enabled, the request must also carry a valid
    ``X-Internal-Service-Key``; otherwise the request is rejected rather than
    silently falling back to an unauthenticated path.

    A request without identity headers returns ``None`` so the caller can use
    the ordinary session-cookie verification path.
    """
    user_id_raw = request.headers.get("X-Forwarded-User-ID")
    role = request.headers.get("X-Forwarded-Role")
    if not user_id_raw and not role:
        return None

    if not settings.trust_forwarded_identity:
        return None

    if not user_id_raw or not role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incomplete forwarded identity headers.",
        )

    verify_internal_service_request(request, settings)

    try:
        user_id = uuid.UUID(user_id_raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid forwarded user identity.",
        ) from exc

    return ForwardedIdentity(
        user_id=user_id,
        username=request.headers.get("X-Forwarded-Username", "user"),
        role=role,
    )

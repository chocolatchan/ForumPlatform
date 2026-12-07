"""FastAPI authentication and CSRF dependencies for Content Service."""

import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import Depends, HTTPException, Request, status

from src.common.forwarded_identity import resolve_forwarded_identity
from src.common.internal_auth import verify_internal_service_request
from src.common.service_auth import INTERNAL_TOKEN_HEADER, resolve_internal_identity
from src.services.content.config import content_settings
from src.services.user.security import verify_csrf_token


@dataclass
class ContentUser:
    """Authenticated user context for Content Service."""

    id: uuid.UUID
    username: str
    role: str
    display_name: str | None = None


# HTTP client hook for dependency injection / mocking in tests
_auth_http_client: httpx.AsyncClient | None = None


def get_auth_http_client() -> httpx.AsyncClient:
    global _auth_http_client
    if _auth_http_client is None:
        _auth_http_client = httpx.AsyncClient(timeout=5.0)
    return _auth_http_client


def set_auth_http_client(client: httpx.AsyncClient | None) -> None:
    global _auth_http_client
    _auth_http_client = client


async def get_current_user(request: Request) -> ContentUser:
    """Validate session cookie against User Service or resolve trusted identity.

    If trusted forwarded headers (e.g., from API Gateway after internal session resolution)
    are present and configured, they can be utilized, but default path validates session cookie
    via internal HTTP call to User Service GET /auth/session.
    """
    cookie_name = content_settings.session_cookie_name
    session_token = request.cookies.get(cookie_name)
    internal = resolve_internal_identity(request, content_settings, "forum-content")
    if internal is not None:
        return ContentUser(
            id=internal.user_id,
            username=internal.username,
            role=internal.role,
        )

    forwarded = resolve_forwarded_identity(request, content_settings)
    if forwarded is not None:
        return ContentUser(
            id=forwarded.user_id,
            username=forwarded.username,
            role=forwarded.role,
        )

    if not session_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required: session cookie missing.",
        )

    client = get_auth_http_client()
    url = f"{content_settings.user_service_url.rstrip('/')}/auth/session"

    try:
        resp = await client.get(
            url,
            headers={
                "Cookie": f"{cookie_name}={session_token}",
                "X-Request-ID": request.headers.get("X-Request-ID", str(uuid.uuid4())),
            },
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Unable to reach User Service for authentication: {exc}",
        ) from exc

    if resp.status_code == 401:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session.",
        )
    elif resp.status_code == 403:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is banned or suspended.",
        )
    elif resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication verification failed.",
        )

    data: dict[str, Any] = resp.json()
    user_info = data.get("user", {})
    return ContentUser(
        id=uuid.UUID(user_info["id"]),
        username=user_info["username"],
        role=user_info.get("role", "member"),
        display_name=user_info.get("display_name"),
    )


async def get_optional_current_user(request: Request) -> ContentUser | None:
    """Optionally resolve current user from session cookie; returns None if unauthenticated."""
    try:
        return await get_current_user(request)
    except HTTPException:
        return None


def require_role(*allowed_roles: str):
    """Enforce role authorization on protected content endpoints."""

    def role_checker(user: ContentUser = Depends(get_current_user)) -> ContentUser:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: requires role in {allowed_roles}, your role is '{user.role}'.",
            )
        return user

    return role_checker


async def verify_csrf_header(request: Request) -> None:
    """Enforce synchronizer CSRF token check (ADR-004) on state-changing requests."""
    if INTERNAL_TOKEN_HEADER in request.headers:
        resolve_internal_identity(request, content_settings, "forum-content")
        return
    cookie_name = content_settings.session_cookie_name
    if cookie_name not in request.cookies:
        return

    csrf_token = request.headers.get("X-CSRF-Token")
    if not csrf_token or not verify_csrf_token(csrf_token, content_settings.csrf_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF token validation failed or missing X-CSRF-Token header.",
        )


async def verify_internal_service_key(request: Request) -> None:
    """Verify internal service-to-service key for internal endpoints."""
    verify_internal_service_request(request, content_settings)

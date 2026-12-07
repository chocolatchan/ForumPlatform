"""Gateway auth-boundary tests for the hybrid JWT/BFF rollout (Phase 4)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient

import src.gateway.app as gateway_app_module
from src.common.jwt_auth import (
    build_jwt_config,
    generate_ed25519_keypair,
    sign_access_token,
    verify_internal_token,
)
from src.common.metrics import MetricsRegistry
from src.gateway.app import app
from src.gateway.auth import (
    GatewayAuthenticator,
    GatewayAuthError,
    is_public_path,
)
from src.gateway.config import GatewaySettings


def make_settings(**overrides: object) -> GatewaySettings:
    private_key, public_key = generate_ed25519_keypair()
    values: dict[str, object] = {
        "environment": "test",
        "auth_mode": "hybrid",
        "internal_service_secret": "test-internal-service-secret-key-at-least-32-chars",
        "jwt_algorithm": "EdDSA",
        "jwt_private_key": private_key,
        "jwt_public_key": public_key,
        "jwt_access_ttl_seconds": 600,
        "jwt_internal_ttl_seconds": 60,
    }
    values.update(overrides)
    return GatewaySettings(_env_file=None, **values)  # type: ignore[arg-type]


def make_authenticator(settings: GatewaySettings) -> GatewayAuthenticator:
    config = build_jwt_config(settings, require_private_key=True)
    return GatewayAuthenticator(
        settings,
        MetricsRegistry("test-gateway"),
        jwt_config=config,
    )


def make_request(headers: dict[str, str] | None = None) -> Request:
    raw_headers = [(key.lower().encode(), value.encode()) for key, value in (headers or {}).items()]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/threads",
        "raw_path": b"/api/v1/threads",
        "query_string": b"",
        "scheme": "http",
        "http_version": "1.1",
        "root_path": "",
        "headers": raw_headers,
        "client": ("127.0.0.1", 9000),
        "server": ("testserver", 80),
    }

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request(scope, receive=receive)


def access_token(
    settings: GatewaySettings,
    *,
    session_id: str | None = None,
    now: datetime | None = None,
) -> tuple[str, str]:
    session = session_id or str(uuid.uuid4())
    config = build_jwt_config(settings, require_private_key=True)
    token = sign_access_token(
        user_id=uuid.uuid4(),
        username="alice",
        role="member",
        session_id=session,
        config=config,
        now=now,
    )
    return token, session


def test_public_auth_paths_are_exempt():
    assert is_public_path("auth/login")
    assert is_public_path("auth/register/verify")
    assert is_public_path("auth/refresh")
    assert is_public_path("auth/recovery/reset")
    assert is_public_path("auth/session")
    assert is_public_path("auth/csrf")
    assert not is_public_path("threads")
    assert not is_public_path("profile")
    assert not is_public_path("auth/logout")


@pytest.mark.asyncio
async def test_valid_bearer_mints_scoped_internal_token_and_identity_headers():
    settings = make_settings()
    authenticator = make_authenticator(settings)
    token, session_id = access_token(settings)

    headers = await authenticator.upstream_headers(
        make_request({"Authorization": f"Bearer {token}"}),
        "content",
    )
    await authenticator.close()

    assert headers["X-Forwarded-User-ID"]
    assert headers["X-Forwarded-Username"] == "alice"
    assert headers["X-Forwarded-Role"] == "member"
    assert headers["X-Internal-Service-Key"] == settings.internal_service_secret

    internal = verify_internal_token(
        headers["X-Internal-Token"], build_jwt_config(settings), expected_audience="forum-content"
    )
    assert internal.audience == "forum-content"
    assert internal.session_id == session_id
    assert internal.username == "alice"


@pytest.mark.asyncio
async def test_audience_differs_per_service():
    settings = make_settings()
    authenticator = make_authenticator(settings)
    token, _ = access_token(settings)

    content_headers = await authenticator.upstream_headers(
        make_request({"Authorization": f"Bearer {token}"}), "content"
    )
    search_headers = await authenticator.upstream_headers(
        make_request({"Authorization": f"Bearer {token}"}), "search"
    )
    await authenticator.close()

    config = build_jwt_config(settings)
    assert (
        verify_internal_token(
            content_headers["X-Internal-Token"], config, expected_audience="forum-content"
        ).audience
        == "forum-content"
    )
    assert (
        verify_internal_token(
            search_headers["X-Internal-Token"], config, expected_audience="forum-search"
        ).audience
        == "forum-search"
    )


@pytest.mark.asyncio
async def test_missing_bearer_falls_back_to_cookie_path():
    settings = make_settings()
    authenticator = make_authenticator(settings)

    headers = await authenticator.upstream_headers(
        make_request({"Cookie": "forum_session=opaque"}), "content"
    )
    await authenticator.close()

    assert headers == {}


@pytest.mark.asyncio
async def test_expired_access_token_is_rejected():
    settings = make_settings()
    authenticator = make_authenticator(settings)
    token, _ = access_token(settings, now=datetime.now(UTC) - timedelta(seconds=1200))

    with pytest.raises(GatewayAuthError) as excinfo:
        await authenticator.upstream_headers(
            make_request({"Authorization": f"Bearer {token}"}), "content"
        )
    await authenticator.close()

    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "TOKEN_EXPIRED"


@pytest.mark.asyncio
async def test_invalid_token_signature_is_rejected():
    settings = make_settings()
    authenticator = make_authenticator(settings)
    other = make_settings()
    token, _ = access_token(other)

    with pytest.raises(GatewayAuthError) as excinfo:
        await authenticator.upstream_headers(
            make_request({"Authorization": f"Bearer {token}"}), "content"
        )
    await authenticator.close()

    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "TOKEN_INVALID"


@pytest.mark.asyncio
async def test_revoked_session_is_rejected_by_denylist():
    settings = make_settings()
    authenticator = make_authenticator(settings)
    token, session_id = access_token(settings)
    await authenticator.denylist.revoke(session_id, 600)

    with pytest.raises(GatewayAuthError) as excinfo:
        await authenticator.upstream_headers(
            make_request({"Authorization": f"Bearer {token}"}), "content"
        )
    await authenticator.close()

    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "TOKEN_REVOKED"


@pytest.mark.asyncio
async def test_malformed_authorization_header_is_rejected():
    settings = make_settings()
    authenticator = make_authenticator(settings)

    with pytest.raises(GatewayAuthError) as excinfo:
        await authenticator.upstream_headers(
            make_request({"Authorization": "Basic abc"}), "content"
        )
    await authenticator.close()

    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "TOKEN_INVALID"


@pytest_asyncio.fixture
async def gateway_client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    with patch.object(gateway_app_module, "http_client", AsyncMock()):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.mark.asyncio
async def test_proxy_injects_identity_and_strips_client_authorization(gateway_client: AsyncClient):
    token, _ = access_token(gateway_app_module.gateway_settings)
    forwarded = AsyncMock(return_value=JSONResponse({"ok": True}))

    with patch.object(gateway_app_module, "forward_request", forwarded):
        response = await gateway_client.get(
            "/api/v1/threads",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    kwargs = forwarded.await_args.kwargs
    assert kwargs["extra_headers"]["X-Forwarded-Role"] == "member"
    assert "Authorization" not in {k.title() for k in kwargs["extra_headers"]}
    assert token not in str(kwargs["extra_headers"])
    # The client token must not be forwarded as an identity header.
    assert kwargs["extra_headers"]["X-Internal-Token"] != token


@pytest.mark.asyncio
async def test_proxy_rejects_expired_bearer_before_forwarding(gateway_client: AsyncClient):
    token, _ = access_token(
        gateway_app_module.gateway_settings,
        now=datetime.now(UTC) - timedelta(seconds=1200),
    )
    forwarded = AsyncMock(return_value=JSONResponse({"ok": True}))

    with patch.object(gateway_app_module, "forward_request", forwarded):
        response = await gateway_client.get(
            "/api/v1/threads",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_EXPIRED"
    forwarded.assert_not_called()


@pytest.mark.asyncio
async def test_public_auth_route_ignores_expired_bearer(gateway_client: AsyncClient):
    token, _ = access_token(
        gateway_app_module.gateway_settings,
        now=datetime.now(UTC) - timedelta(seconds=1200),
    )
    forwarded = AsyncMock(return_value=JSONResponse({"ok": True}))

    with patch.object(gateway_app_module, "forward_request", forwarded):
        response = await gateway_client.post(
            "/api/v1/auth/refresh",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    kwargs = forwarded.await_args.kwargs
    assert kwargs["extra_headers"] == {}


def test_cors_options_are_allowlist_only_and_allow_credentials():
    options = gateway_app_module.cors_middleware_options(
        make_settings(cors_allowed_origins=["https://forum.example"])
    )

    assert options is not None
    assert options["allow_origins"] == ["https://forum.example"]
    assert options["allow_credentials"] is True
    assert "Authorization" in options["allow_headers"]
    assert gateway_app_module.cors_middleware_options(make_settings()) is None


@pytest.mark.asyncio
async def test_cors_preflight_only_echoes_allowlisted_origin():
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware

    options = gateway_app_module.cors_middleware_options(
        make_settings(cors_allowed_origins=["https://forum.example"])
    )
    probe = FastAPI()
    probe.add_middleware(CORSMiddleware, **options)  # type: ignore[arg-type]

    @probe.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    transport = ASGITransport(app=probe)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        allowed = await client.options(
            "/ping",
            headers={
                "Origin": "https://forum.example",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization",
            },
        )
        denied = await client.options(
            "/ping",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "https://forum.example"
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "authorization" in allowed.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-origin" not in denied.headers


@pytest.mark.asyncio
async def test_gateway_rate_limit_returns_canonical_429(gateway_client: AsyncClient):
    from src.common.rate_limit import SlidingWindowRateLimiter

    limiter = SlidingWindowRateLimiter(1, window_seconds=60)
    forwarded = AsyncMock(return_value=JSONResponse({"ok": True}))

    with (
        patch.object(gateway_app_module, "gateway_rate_limiter", limiter),
        patch.object(gateway_app_module, "forward_request", forwarded),
    ):
        first = await gateway_client.get("/api/v1/threads")
        second = await gateway_client.get("/api/v1/threads")

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "RATE_LIMITED"
    assert forwarded.await_count == 1


@pytest.mark.asyncio
async def test_cookie_auth_mode_skips_bearer_verification_for_rollback():
    authenticator = make_authenticator(make_settings(auth_mode="cookie"))

    headers = await authenticator.upstream_headers(
        make_request({"Authorization": "Bearer not-a-token"}), "content"
    )
    await authenticator.close()

    assert headers == {}

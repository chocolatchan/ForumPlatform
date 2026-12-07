"""Phase 5: downstream services trust Gateway-issued internal JWTs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends, FastAPI, Request
from httpx import ASGITransport, AsyncClient

from src.common.jwt_auth import build_jwt_config, sign_internal_token
from src.common.service_auth import resolve_internal_identity
from src.services.content.auth import ContentUser, get_current_user, verify_csrf_header
from src.services.content.config import content_settings

AUDIENCE = "forum-content"


def make_token(
    *,
    audience: str = AUDIENCE,
    now: datetime | None = None,
    user_id: uuid.UUID | None = None,
) -> str:
    config = build_jwt_config(content_settings)
    return sign_internal_token(
        user_id=user_id or uuid.uuid4(),
        username="alice",
        role="member",
        session_id="session-123",
        audience=audience,
        config=config,
        now=now,
    )


def make_request(headers: dict[str, str]) -> Request:
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/whoami",
        "raw_path": b"/whoami",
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


def test_valid_internal_token_resolves_identity():
    user_id = uuid.uuid4()
    identity = resolve_internal_identity(
        make_request({"X-Internal-Token": make_token(user_id=user_id)}),
        content_settings,
        AUDIENCE,
    )

    assert identity is not None
    assert identity.user_id == user_id
    assert identity.username == "alice"
    assert identity.role == "member"
    assert identity.session_id == "session-123"


def test_missing_internal_token_returns_none():
    assert resolve_internal_identity(make_request({}), content_settings, AUDIENCE) is None


def test_wrong_audience_is_rejected():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        resolve_internal_identity(
            make_request({"X-Internal-Token": make_token(audience="forum-search")}),
            content_settings,
            AUDIENCE,
        )
    assert excinfo.value.status_code == 401


def test_expired_internal_token_is_rejected():
    from fastapi import HTTPException

    token = make_token(now=datetime.now(UTC) - timedelta(seconds=300))
    with pytest.raises(HTTPException) as excinfo:
        resolve_internal_identity(
            make_request({"X-Internal-Token": token}), content_settings, AUDIENCE
        )
    assert excinfo.value.status_code == 401


def test_tampered_internal_token_is_rejected():
    from fastapi import HTTPException

    token = make_token()
    tampered = f"{token[:-4]}AAAA"
    with pytest.raises(HTTPException) as excinfo:
        resolve_internal_identity(
            make_request({"X-Internal-Token": tampered}), content_settings, AUDIENCE
        )
    assert excinfo.value.status_code == 401


def build_probe_app() -> FastAPI:
    app = FastAPI()

    @app.get("/whoami")
    async def whoami(user: ContentUser = Depends(get_current_user)) -> dict[str, str]:
        return {"id": str(user.id), "role": user.role}

    @app.post("/mutate", dependencies=[Depends(verify_csrf_header)])
    async def mutate() -> dict[str, bool]:
        return {"ok": True}

    return app


@pytest.mark.asyncio
async def test_service_accepts_internal_token_without_cookie(monkeypatch):
    monkeypatch.setattr(content_settings, "trust_forwarded_identity", False)
    transport = ASGITransport(app=build_probe_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/whoami", headers={"X-Internal-Token": make_token()})

    assert response.status_code == 200
    assert response.json()["role"] == "member"


@pytest.mark.asyncio
async def test_service_ignores_raw_forwarded_headers_when_trust_disabled(monkeypatch):
    monkeypatch.setattr(content_settings, "trust_forwarded_identity", False)
    transport = ASGITransport(app=build_probe_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/whoami",
            headers={
                "X-Forwarded-User-ID": str(uuid.uuid4()),
                "X-Forwarded-Role": "admin",
                "X-Internal-Service-Key": "test-internal-service-secret-key-at-least-32-chars",
            },
        )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_internal_token_skips_csrf_but_forged_token_does_not(monkeypatch):
    monkeypatch.setattr(content_settings, "trust_forwarded_identity", False)
    transport = ASGITransport(app=build_probe_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        valid = await client.post("/mutate", headers={"X-Internal-Token": make_token()})
        client.cookies.set("forum_session", "present")
        forged = await client.post(
            "/mutate",
            headers={"X-Internal-Token": "not-a-token"},
        )

    assert valid.status_code == 200
    assert forged.status_code == 401

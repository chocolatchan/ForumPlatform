"""Phase 3: access-token issuance, refresh rotation, and session revocation."""

import os
import shutil
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import src.services.user.app as user_app_mod
import src.services.user.database as user_db_module
from src.common.database import DatabaseSessionManager
from src.common.jwt_auth import verify_access_token
from src.services.user.app import app as user_app
from src.services.user.config import user_settings
from src.services.user.models import Account, Session
from src.services.user.models import Base as UserBase
from src.services.user.security import hash_password, hash_secret
from src.services.user.session_tokens import get_jwt_config, token_denylist

DB_PATH = "/tmp/test_forum_jwt_phase3.db"
DB_URL = f"sqlite+aiosqlite:///{DB_PATH}"
PASSWORD = "Str0ng-Passw0rd!"


@pytest_asyncio.fixture(scope="module", autouse=True)
async def setup_jwt_database() -> AsyncGenerator[None, None]:
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    # SQLite schemas are attached from a shared directory; start clean so
    # accounts from another test module cannot collide.
    if os.path.exists("/tmp/sqlite_schemas"):
        shutil.rmtree("/tmp/sqlite_schemas")

    test_db = DatabaseSessionManager(DB_URL)
    async with test_db.engine.begin() as conn:
        await conn.run_sync(UserBase.metadata.create_all)

    original = user_db_module.user_db
    user_db_module.user_db = test_db
    user_app_mod.user_db = test_db
    try:
        yield
    finally:
        await test_db.close()
        user_db_module.user_db = original
        user_app_mod.user_db = original
        if os.path.exists(DB_PATH):
            os.remove(DB_PATH)


@pytest_asyncio.fixture(autouse=True)
async def reset_phase3_state() -> AsyncGenerator[None, None]:
    await token_denylist.clear_memory()
    user_app_mod.rate_limiter_login.reset()
    user_app_mod.rate_limiter_refresh.reset()
    yield
    await token_denylist.clear_memory()
    user_app_mod.rate_limiter_login.reset()
    user_app_mod.rate_limiter_refresh.reset()


async def create_account(username: str, *, role: str = "member") -> uuid.UUID:
    account_id = uuid.uuid4()
    async with user_db_module.user_db.transaction() as session:
        session.add(
            Account(
                id=account_id,
                username=username,
                username_normalized=username.lower(),
                display_name=username.title(),
                email=f"{username}@example.test",
                email_normalized=f"{username}@example.test",
                password_hash=hash_password(PASSWORD),
                role=role,
                is_banned=False,
            )
        )
    return account_id


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def login(client: AsyncClient, username: str) -> dict:
    response = await client.post(
        "/auth/login",
        json={"login": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def csrf_headers(client: AsyncClient) -> dict[str, str]:
    response = await client.get("/auth/csrf")
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json()["csrf_token"]}


async def session_for(account_id: uuid.UUID) -> Session:
    async with user_db_module.user_db.session() as session:
        return (
            await session.execute(select(Session).where(Session.account_id == account_id))
        ).scalar_one()


@pytest.mark.asyncio
async def test_login_returns_verifiable_access_token():
    account_id = await create_account("alice")
    async with client_for(user_app) as client:
        body = await login(client, "alice")

    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 600
    assert "access_token" in body
    assert "forum_session" in client.cookies

    claims = verify_access_token(body["access_token"], get_jwt_config())
    assert claims.user_id == account_id
    assert claims.username == "alice"
    assert claims.role == "member"
    assert claims.expires_at - claims.issued_at == 600


@pytest.mark.asyncio
async def test_cookie_session_still_works_alongside_token():
    await create_account("cookieuser")
    async with client_for(user_app) as client:
        await login(client, "cookieuser")
        response = await client.get("/auth/session")

    assert response.status_code == 200
    assert response.json()["user"]["username"] == "cookieuser"


@pytest.mark.asyncio
async def test_refresh_rotates_cookie_and_keeps_session_id():
    account_id = await create_account("refresher")
    cookie_name = user_settings.session_cookie_name

    async with client_for(user_app) as client:
        first = await login(client, "refresher")
        old_refresh = client.cookies.get(cookie_name)
        first_claims = verify_access_token(first["access_token"], get_jwt_config())

        response = await client.post("/auth/refresh")
        assert response.status_code == 200, response.text
        new_refresh = client.cookies.get(cookie_name)
        second = response.json()

    assert old_refresh and new_refresh
    assert new_refresh != old_refresh
    second_claims = verify_access_token(second["access_token"], get_jwt_config())
    assert second_claims.session_id == first_claims.session_id

    session = await session_for(account_id)
    assert session.session_token_hash == hash_secret(new_refresh)
    assert session.previous_token_hash == hash_secret(old_refresh)
    assert session.previous_token_valid_until is not None


@pytest.mark.asyncio
async def test_refresh_accepts_previous_token_within_grace_window():
    await create_account("multitab")
    cookie_name = user_settings.session_cookie_name

    async with client_for(user_app) as client:
        await login(client, "multitab")
        old_refresh = client.cookies.get(cookie_name)
        assert (await client.post("/auth/refresh")).status_code == 200

        # A concurrent tab still holds the previous cookie.
        client.cookies.set(cookie_name, old_refresh)
        response = await client.post("/auth/refresh")

    assert response.status_code == 200, response.text
    assert "access_token" in response.json()


@pytest.mark.asyncio
async def test_refresh_reuse_after_grace_revokes_session():
    account_id = await create_account("replayer")
    cookie_name = user_settings.session_cookie_name

    async with client_for(user_app) as client:
        await login(client, "replayer")
        old_refresh = client.cookies.get(cookie_name)
        assert (await client.post("/auth/refresh")).status_code == 200

    # Move the grace window into the past, then replay the rotated token.
    async with user_db_module.user_db.transaction() as session:
        record = (
            await session.execute(select(Session).where(Session.account_id == account_id))
        ).scalar_one()
        record.previous_token_valid_until = datetime.now(UTC) - timedelta(seconds=1)
        session_id = record.id

    async with client_for(user_app) as client:
        client.cookies.set(cookie_name, old_refresh)
        response = await client.post("/auth/refresh")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "REFRESH_TOKEN_REUSED"
    assert await token_denylist.is_revoked(str(session_id)) is True

    session = await session_for(account_id)
    assert session.revoked_at is not None
    assert session.revocation_reason == "refresh_token_reuse"


@pytest.mark.asyncio
async def test_refresh_without_token_is_rejected():
    async with client_for(user_app) as client:
        response = await client.post("/auth/refresh")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"


@pytest.mark.asyncio
async def test_logout_denylists_session_and_clears_cookie():
    account_id = await create_account("logoutuser")
    async with client_for(user_app) as client:
        body = await login(client, "logoutuser")
        claims = verify_access_token(body["access_token"], get_jwt_config())
        headers = await csrf_headers(client)

        response = await client.post("/auth/logout", headers=headers)
        assert response.status_code == 204

        assert await token_denylist.is_revoked(claims.session_id) is True
        assert (await client.get("/auth/session")).status_code == 401

    session = await session_for(account_id)
    assert session.revoked_at is not None
    assert session.revocation_reason == "user_logout"


@pytest.mark.asyncio
async def test_role_change_revokes_and_denylists_member_session():
    member_id = await create_account("memberuser")
    await create_account("adminuser", role="admin")

    async with client_for(user_app) as member_client, client_for(user_app) as admin_client:
        member_body = await login(member_client, "memberuser")
        member_claims = verify_access_token(member_body["access_token"], get_jwt_config())

        await login(admin_client, "adminuser")
        headers = await csrf_headers(admin_client)
        response = await admin_client.patch(
            f"/admin/users/{member_id}/role",
            json={"role": "moderator"},
            headers=headers,
        )
        assert response.status_code == 200, response.text

        assert await token_denylist.is_revoked(member_claims.session_id) is True
        assert (await member_client.get("/auth/session")).status_code == 401


@pytest.mark.asyncio
async def test_ban_revokes_and_denylists_member_session():
    member_id = await create_account("banneduser")
    await create_account("moduser", role="moderator")

    async with client_for(user_app) as member_client, client_for(user_app) as mod_client:
        member_body = await login(member_client, "banneduser")
        member_claims = verify_access_token(member_body["access_token"], get_jwt_config())

        await login(mod_client, "moduser")
        headers = await csrf_headers(mod_client)
        response = await mod_client.put(
            f"/admin/users/{member_id}/ban",
            json={"is_banned": True, "ban_reason": "policy violation"},
            headers=headers,
        )
        assert response.status_code == 200, response.text

        assert await token_denylist.is_revoked(member_claims.session_id) is True
        # The session is revoked first, so the cookie path reports 401; either
        # 401 or 403 is a valid denial for a banned account.
        assert (await member_client.get("/auth/session")).status_code in (401, 403)


@pytest.mark.asyncio
async def test_cookie_auth_mode_disables_token_and_refresh(monkeypatch):
    await create_account("cookiemode")
    original_mode = user_settings.auth_mode
    try:
        user_settings.auth_mode = "cookie"
        async with client_for(user_app) as client:
            body = await login(client, "cookiemode")
            assert "access_token" not in body

            response = await client.post("/auth/refresh")
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "REFRESH_DISABLED"
    finally:
        user_settings.auth_mode = original_mode

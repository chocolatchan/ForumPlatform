"""Access-token issuance and session revocation helpers for the User Service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.common.jwt_auth import JWTConfig, build_jwt_config, sign_access_token
from src.common.token_denylist import TokenDenylist
from src.services.user.config import user_settings
from src.services.user.models import Account, Session

token_denylist = TokenDenylist(user_settings.redis_url)


@lru_cache(maxsize=1)
def get_jwt_config() -> JWTConfig:
    """Return the process-wide JWT configuration (built once, lazily)."""
    return build_jwt_config(user_settings, require_private_key=True)


def access_token_ttl_seconds() -> int:
    """Lifetime used for access tokens and their denylist entries."""
    config = get_jwt_config()
    return config.access_ttl_seconds + config.leeway_seconds


def issue_access_token(
    account: Account,
    session_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> tuple[str, int]:
    """Sign an access token for an authenticated account/session pair."""
    config = get_jwt_config()
    token = sign_access_token(
        user_id=account.id,
        username=account.username,
        role=account.role,
        session_id=str(session_id),
        config=config,
        now=now,
    )
    return token, config.access_ttl_seconds


async def deny_session_ids(session_ids: list[uuid.UUID]) -> None:
    """Insert revoked session ids into the access-token denylist."""
    if not session_ids:
        return
    await token_denylist.revoke_many(
        [str(session_id) for session_id in session_ids],
        access_token_ttl_seconds(),
    )


async def revoke_active_sessions(
    db_session: AsyncSession,
    *,
    account_id: uuid.UUID,
    reason: str,
    now: datetime | None = None,
    exclude_session_id: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Revoke active sessions for an account and return their ids.

    The caller must add the returned ids to the denylist after its database
    transaction commits, so a rollback never denies a still-valid token.
    """
    revoked_at = now or datetime.now(UTC)
    stmt = select(Session.id).where(
        Session.account_id == account_id,
        Session.revoked_at.is_(None),
    )
    if exclude_session_id is not None:
        stmt = stmt.where(Session.id != exclude_session_id)

    session_ids = list((await db_session.execute(stmt)).scalars().all())
    if session_ids:
        await db_session.execute(
            update(Session)
            .where(Session.id.in_(session_ids))
            .values(revoked_at=revoked_at, revocation_reason=reason)
        )
    return session_ids

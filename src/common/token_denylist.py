"""Access-token denylist backed by Redis with an in-process fallback."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_PREFIX = "jwt:deny:"


class TokenDenylist:
    """Track revoked JWT session ids until the token could have expired.

    Redis is the production backend so every service instance sees the same
    revocation state.  When no Redis URL is configured (development and unit
    tests), an in-process map with the same TTL semantics is used instead.
    """

    def __init__(self, redis_url: str = "", *, prefix: str = DEFAULT_PREFIX) -> None:
        self._redis_url = redis_url.strip()
        self._prefix = prefix
        self._redis: Any | None = None
        self._memory: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def _key(self, session_id: str) -> str:
        return f"{self._prefix}{session_id}"

    async def _client(self) -> Any | None:
        if not self._redis_url:
            return None
        if self._redis is None:
            try:
                from redis.asyncio import from_url

                self._redis = from_url(self._redis_url, decode_responses=True)
            except Exception as exc:  # pragma: no cover - misconfiguration
                logger.warning("Unable to create Redis client for denylist: %s", exc)
                return None
        return self._redis

    async def revoke(self, session_id: str, ttl_seconds: int) -> None:
        """Deny a session id for ``ttl_seconds`` (minimum 1 second)."""
        ttl = max(1, int(ttl_seconds))
        key = self._key(session_id)
        client = await self._client()
        if client is not None:
            try:
                await client.set(key, "1", ex=ttl)
                return
            except Exception as exc:
                logger.warning(
                    "Redis denylist write failed; falling back to in-process state: %s", exc
                )
        async with self._lock:
            self._memory[key] = asyncio.get_running_loop().time() + ttl

    async def revoke_many(self, session_ids: list[str], ttl_seconds: int) -> None:
        """Deny multiple session ids, sharing one TTL."""
        for session_id in session_ids:
            await self.revoke(session_id, ttl_seconds)

    async def is_revoked(self, session_id: str) -> bool:
        """Return whether a session id is currently denied."""
        key = self._key(session_id)
        client = await self._client()
        if client is not None:
            try:
                return bool(await client.exists(key))
            except Exception as exc:
                logger.warning(
                    "Redis denylist read failed; falling back to in-process state: %s", exc
                )
        async with self._lock:
            expires_at = self._memory.get(key)
            if expires_at is None:
                return False
            if expires_at <= asyncio.get_running_loop().time():
                self._memory.pop(key, None)
                return False
            return True

    async def clear_memory(self) -> None:
        """Clear only the in-process fallback state (used by tests)."""
        async with self._lock:
            self._memory.clear()

    async def close(self) -> None:
        """Release the Redis connection if one was created."""
        if self._redis is not None:
            try:
                await self._redis.aclose()
            finally:
                self._redis = None

import asyncio
import secrets
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.services.user.security import hash_password

password = secrets.token_urlsafe(24)
admin_id = uuid.UUID("f87c48fb-8d75-4fb9-8a6d-0e74cbeea581")
engine = create_async_engine(
    "postgresql+asyncpg://forum_admin:forum_dev_password@localhost:5432/forum_users"
)

async def reset():
    async with engine.begin() as conn:
        await conn.execute(text("""
            TRUNCATE TABLE
                users.accounts,
                users.pending_registrations,
                users.outbox_events
            RESTART IDENTITY CASCADE
        """))
        await conn.execute(text("""
            INSERT INTO users.accounts
                (id, username, username_normalized, display_name,
                 email, email_normalized, password_hash, role, is_banned)
            VALUES
                (:id, 'admin', 'admin', 'Forum Administrator',
                 'admin@forumplatform.local', 'admin@forumplatform.local',
                 :password_hash, 'admin', false)
        """), {"id": admin_id, "password_hash": hash_password(password)})
    await engine.dispose()

asyncio.run(reset())
print("Admin login: admin")
print("Admin email: admin@forumplatform.local")
print(f"Admin password: {password}")

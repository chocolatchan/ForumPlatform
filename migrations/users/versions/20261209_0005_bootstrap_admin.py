"""Create the fixed bootstrap administrator account.

Revision ID: users_0005
Revises: users_0004
Create Date: 2026-12-09 00:00:00
"""

import os
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from src.services.user.security import hash_password

revision: str = "users_0005"
down_revision: str | None = "users_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADMIN_ID = uuid.UUID("f87c48fb-8d75-4fb9-8a6d-0e74cbeea581")
ADMIN_USERNAME = "admin"
ADMIN_EMAIL = "admin@forumplatform.local"


def upgrade() -> None:
    password = os.getenv("INITIAL_ADMIN_PASSWORD", "")
    if len(password) < 16:
        raise RuntimeError(
            "Set INITIAL_ADMIN_PASSWORD to a unique password of at least 16 characters "
            "before applying users_0005."
        )

    connection = op.get_bind()
    existing = (
        connection.execute(
            sa.text(
                "SELECT id, username_normalized, email_normalized, role "
                "FROM users.accounts "
                "WHERE id = :id OR username_normalized = :username OR email_normalized = :email"
            ),
            {"id": ADMIN_ID, "username": ADMIN_USERNAME, "email": ADMIN_EMAIL},
        )
        .mappings()
        .first()
    )

    if existing:
        matches_bootstrap_admin = (
            existing["id"] == ADMIN_ID
            and existing["username_normalized"] == ADMIN_USERNAME
            and existing["email_normalized"] == ADMIN_EMAIL
            and existing["role"] == "admin"
        )
        if matches_bootstrap_admin:
            return
        raise RuntimeError(
            "Cannot create the bootstrap administrator: its fixed ID, username, or email "
            "already belongs to a different account. Resolve the collision before migrating."
        )

    connection.execute(
        sa.text(
            "INSERT INTO users.accounts "
            "(id, username, username_normalized, display_name, email, email_normalized, "
            "password_hash, role, is_banned) "
            "VALUES (:id, :username, :username_normalized, :display_name, :email, "
            ":email_normalized, :password_hash, 'admin', false)"
        ),
        {
            "id": ADMIN_ID,
            "username": ADMIN_USERNAME,
            "username_normalized": ADMIN_USERNAME,
            "display_name": "Forum Administrator",
            "email": ADMIN_EMAIL,
            "email_normalized": ADMIN_EMAIL,
            "password_hash": hash_password(password),
        },
    )


def downgrade() -> None:
    # Keep this privileged account across schema rollbacks so a downgrade cannot
    # unexpectedly delete an administrator that may already own forum activity.
    pass

"""Add refresh-token rotation grace columns to users.sessions.

Revision ID: users_0004
Revises: users_0003
Create Date: 2026-12-07 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "users_0004"
down_revision: str | None = "users_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("previous_token_hash", sa.Text(), nullable=True),
        schema="users",
    )
    op.add_column(
        "sessions",
        sa.Column("previous_token_valid_until", sa.DateTime(timezone=True), nullable=True),
        schema="users",
    )
    op.create_index(
        "ix_sessions_previous_token_hash",
        "sessions",
        ["previous_token_hash"],
        unique=False,
        schema="users",
    )


def downgrade() -> None:
    op.drop_index("ix_sessions_previous_token_hash", table_name="sessions", schema="users")
    op.drop_column("sessions", "previous_token_valid_until", schema="users")
    op.drop_column("sessions", "previous_token_hash", schema="users")

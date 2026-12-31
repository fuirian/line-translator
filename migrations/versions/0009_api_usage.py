"""api_usage

Revision ID: 0009_api_usage
Revises: 0008_user_is_paid
Create Date: 2026-12-31 09:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_api_usage"
down_revision: str | None = "0008_user_is_paid"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "api_usage",
        sa.Column("engine", sa.String(length=16), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("chars", sa.Integer(), nullable=False),
        sa.Column("exhausted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("engine", "month"),
    )


def downgrade() -> None:
    op.drop_table("api_usage")

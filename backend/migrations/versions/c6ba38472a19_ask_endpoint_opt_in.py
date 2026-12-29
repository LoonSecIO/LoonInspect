"""Require explicit approval before Ask uses a saved HTTPS router."""

import sqlalchemy as sa
from alembic import op

revision = "c6ba38472a19"
down_revision = "b7e2f4a9c610"
branch_labels = None
depends_on = None

MIN_READABLE_RELEASE = "v1.9.0"


def upgrade() -> None:
    op.add_column("ai_provider_configs", sa.Column("allow_ask", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("ai_provider_configs", "allow_ask")

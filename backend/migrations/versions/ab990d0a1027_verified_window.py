"""Keep the verified context window with its provider, endpoint and model."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "ab990d0a1027"
down_revision = "b975d4e2a016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_provider_configs", sa.Column("verified_window", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_provider_configs", "verified_window")

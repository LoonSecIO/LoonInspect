"""A connection can be retired: no longer read, its credentials removed, its Macs' history kept."""

import sqlalchemy as sa
from alembic import op

revision = "b7e2f4a9c610"
down_revision = "a1237d35c410"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mdm_connections", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("mdm_connections", "retired_at")

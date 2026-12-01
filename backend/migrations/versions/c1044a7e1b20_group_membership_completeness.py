"""Remember whether Jamf returned a complete group membership list."""

import sqlalchemy as sa
from alembic import op

revision = "c1044a7e1b20"
down_revision = "ab990d0a1027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # v0 canonicalized missing, null and empty lists identically. Only a fresh read can distinguish them.
    op.add_column("observation_spans", sa.Column("group_memberships_complete", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("observation_spans", "group_memberships_complete")

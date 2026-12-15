"""Opt-in Jamf definition tracking and a separate Platform identity."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b8279ad38dce"
down_revision = "f958d63e1b21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mdm_connections", sa.Column("tracking_settings", postgresql.JSONB()))
    op.add_column("mdm_connections", sa.Column("tracking_coverage", postgresql.JSONB()))
    op.add_column("mdm_connections", sa.Column("platform_environment_id", sa.String(36)))
    op.add_column("mdm_connections", sa.Column("platform_secret_encrypted", sa.Text()))
    op.create_unique_constraint("uq_mdm_platform_environment", "mdm_connections", ["tenant_id", "platform_environment_id"])


def downgrade() -> None:
    op.drop_constraint("uq_mdm_platform_environment", "mdm_connections", type_="unique")
    for column in ("platform_secret_encrypted", "platform_environment_id", "tracking_coverage", "tracking_settings"):
        op.drop_column("mdm_connections", column)

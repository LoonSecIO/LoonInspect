"""Opt-in Jamf definition tracking and a separate Platform identity."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b8279ad38dce"
down_revision = "f958d63e1b21"
branch_labels = None
depends_on = None

MIN_READABLE_RELEASE = "v1.6.1"
# release-note: Jamf tracking adds optional connection fields. The v1.6.1 app can read the upgraded database.
_PREVIOUS_RELEASE = "v1.5.1"


def upgrade() -> None:
    op.add_column("mdm_connections", sa.Column("tracking_settings", postgresql.JSONB()))
    op.add_column("mdm_connections", sa.Column("tracking_coverage", postgresql.JSONB()))
    op.add_column("mdm_connections", sa.Column("platform_environment_id", sa.String(36)))
    op.add_column("mdm_connections", sa.Column("platform_secret_encrypted", sa.Text()))
    op.create_unique_constraint("uq_mdm_platform_environment", "mdm_connections", ["tenant_id", "platform_environment_id"])
    op.execute(f"UPDATE schema_release SET min_readable_release = '{MIN_READABLE_RELEASE}' WHERE id = 1")


def downgrade() -> None:
    op.execute(f"UPDATE schema_release SET min_readable_release = '{_PREVIOUS_RELEASE}' WHERE id = 1")
    op.drop_constraint("uq_mdm_platform_environment", "mdm_connections", type_="unique")
    for column in ("platform_secret_encrypted", "platform_environment_id", "tracking_coverage", "tracking_settings"):
        op.drop_column("mdm_connections", column)

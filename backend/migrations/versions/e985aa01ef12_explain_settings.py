"""Tenant Explain settings, off until configured (#985)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "e985aa01ef12"
down_revision = "e976bf7182ac"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tenant = "current_setting('looninspect.tenant_id')::uuid"
    op.create_table(
        "explain_settings",
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
                  primary_key=True, server_default=sa.text(tenant)),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("provider", sa.String(32)),
        sa.Column("sources", JSONB(), nullable=False),
    )
    op.execute("ALTER TABLE explain_settings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE explain_settings FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON explain_settings USING (tenant_id = {tenant}) WITH CHECK (tenant_id = {tenant})")


def downgrade() -> None:
    op.drop_table("explain_settings")

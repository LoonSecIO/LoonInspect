"""agent_orders and agent_findings: a question the agent asks again each day, and what differed between two of its answers (#1169).

An order is kept from a run that had just ended with a checked answer. Its row holds the person,
their home organization, and the credential generation, how that session had signed in and the
read permissions as they stood when it was kept or last renewed, with the checked facts of its
last answered run. A finding holds what
code found different between two such answers: where each fact is, its value before and after,
and what produced the later answer. Neither table holds a tool result or any of the model's words.

Each stored answer keeps the permissions it was read with: an order's row for its last answer,
and a finding for both of its answers. A run of an order can read with less than the order may,
and a run's own row goes after 30 days, so the list is kept beside what it describes and a read
can refuse a person who has since lost one of them.

Both are tenant-owned, with row-level security enabled and forced as on every tenant table. The
policy knows the organization and not the person, so the modules that read them filter on the
account wherever a read or a write is a person's own. A row goes with its account
(ON DELETE CASCADE), and a finding with its order.

Expand only. `9dd003edc208` already recorded that v1.7.1's image reads this schema, and that
image names neither table, so the stamp is not written again. Downgrade drops both tables with
their rows.

Revision ID: 0eb88cf89c29
Revises: 9dd003edc208
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0eb88cf89c29"
down_revision = "9dd003edc208"
branch_labels = None
depends_on = None

_TENANT = "current_setting('looninspect.tenant_id')::uuid"


def upgrade():
    op.create_table(
        "agent_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), server_default=sa.text(_TENANT), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("home_tenant_id", sa.Uuid(), nullable=False),
        sa.Column("author_label", sa.String(length=320), nullable=False),
        sa.Column("question", sa.String(length=500), nullable=False),
        sa.Column("from_run_id", sa.Uuid(), nullable=False),
        sa.Column("auth_method", sa.String(length=32), nullable=False),
        sa.Column("credential_generation", sa.Integer(), nullable=False),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("state_reason", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("renewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ask_again", sa.Boolean(), nullable=False),
        sa.Column("last_run_id", sa.Uuid(), nullable=True),
        sa.Column("last_outcome", sa.String(length=32), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("misses", sa.Integer(), nullable=False),
        sa.Column("last_answer", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_answer_permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["home_tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_orders_tenant_account", "agent_orders", ["tenant_id", "account_id"])
    op.create_index("ix_agent_orders_tenant_state_next_run", "agent_orders", ["tenant_id", "state", "next_run_at"])
    op.execute("ALTER TABLE agent_orders ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agent_orders FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON agent_orders USING (tenant_id = {_TENANT}) WITH CHECK (tenant_id = {_TENANT})")

    op.create_table(
        "agent_findings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), server_default=sa.text(_TENANT), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("tools", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_id"], ["agent_orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_findings_tenant_order_created", "agent_findings", ["tenant_id", "order_id", "created_at"])
    op.execute("ALTER TABLE agent_findings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agent_findings FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON agent_findings USING (tenant_id = {_TENANT}) WITH CHECK (tenant_id = {_TENANT})")


def downgrade():
    op.drop_table("agent_findings")
    op.drop_table("agent_orders")

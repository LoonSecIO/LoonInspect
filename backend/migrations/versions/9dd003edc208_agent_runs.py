"""agent_runs: one row for each question asked of the agent (#1169).

Written when a run starts and once more when it ends: who asked, the question, the model, the
outcome word, the checked answer and the tool calls the model asked for. No tool result is stored
and none of the model's turns.

Tenant-owned, with row-level security enabled and forced as on every tenant table. The policy
knows the organization and not the person, so `app.agent.runs.read` is the one read and it filters
on the account. A row goes with its account (ON DELETE CASCADE), and after 30 days by the nightly
`app.agent.runs.purge`.

Expand only, and the first migration since v1.7.1, so it records that v1.7.1's image reads this
schema (docs/BRANCHING.md §1.1): that image never names the table. Downgrade drops the table with
its rows and puts back the v1.5.1 stamp that `1556c8342bee` wrote.

Revision ID: 9dd003edc208
Revises: f958d63e1b21
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "9dd003edc208"
down_revision = "f958d63e1b21"
branch_labels = None
depends_on = None

MIN_READABLE_RELEASE = "v1.7.1"
# release-note: Adds one table; v1.7.1 is the rollback floor. Earlier releases need their backup.
_PREVIOUS_RELEASE = "v1.5.1"

_TENANT = "current_setting('looninspect.tenant_id')::uuid"


def upgrade():
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), server_default=sa.text(_TENANT), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=True),
        sa.Column("question", sa.String(length=500), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("answer", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("trail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("model_calls", sa.Integer(), nullable=False),
        sa.Column("tool_calls", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("answer_trimmed", sa.Boolean(), nullable=False),
        sa.Column("calls_left_out", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_runs_tenant_account_started", "agent_runs", ["tenant_id", "account_id", "started_at"])
    op.execute("ALTER TABLE agent_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agent_runs FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON agent_runs USING (tenant_id = {_TENANT}) WITH CHECK (tenant_id = {_TENANT})")
    op.execute(f"UPDATE schema_release SET min_readable_release = '{MIN_READABLE_RELEASE}' WHERE id = 1")


def downgrade():
    op.execute(f"UPDATE schema_release SET min_readable_release = '{_PREVIOUS_RELEASE}' WHERE id = 1")
    op.drop_table("agent_runs")

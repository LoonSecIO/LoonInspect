"""agent_runs.order_id and agent_orders.stopped_at: a standing order's runs, told apart, and when an order was stopped (#1169).

The worker asks a kept question again as its author, so an order's run is a row of `agent_runs`
like a person's, under the author's account. `agent_runs.order_id` names the order a run was
started for, and is NULL for a question a person asked. The organization's daily budget for
standing orders counts only the rows that have one. No foreign key: an author can delete an order
while its runs' rows are kept for their 30 days, and those rows still count against the budget, as
`agent_findings.run_id` has none for the same reason. A partial index over the order rows serves
the budget's sum, which reads one organization's last 24 hours.

`agent_orders.stopped_at` is when an administrator stopped the order. A stopped order is deleted,
with its findings, 30 days after its stop. Until now a stop recorded no time.

Rows already there take NULL. Nothing started an order's run before this revision, so every run
is a person's. An order stopped before it goes by its expiry, which is at most 30 days later.

Expand only. An older image reads both tables by the columns it knows, so no stamp is written.
Downgrade drops the index and both columns: an order's runs then read as their author's runs,
which they are.

Revision ID: 6623d3a24b2f
Revises: 9bb667a3084a
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op

revision = "6623d3a24b2f"
down_revision = "9bb667a3084a"
branch_labels = None
depends_on = None

INDEX = "ix_agent_runs_tenant_order_started"


def upgrade():
    op.add_column("agent_runs", sa.Column("order_id", sa.Uuid(), nullable=True))
    op.create_index(
        INDEX,
        "agent_runs",
        ["tenant_id", "started_at"],
        postgresql_where=sa.text("order_id IS NOT NULL"),
    )
    op.add_column("agent_orders", sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("agent_orders", "stopped_at")
    op.drop_index(INDEX, table_name="agent_runs")
    op.drop_column("agent_runs", "order_id")

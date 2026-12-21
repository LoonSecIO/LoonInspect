"""accounts.sessions_ended_at and agent_orders.session_created_at: an administrator's removal of a second factor or of passkeys holds the account's standing orders (#1169).

An administrator who removes an account's second factor, or its passkeys, ends every session the
account has. A standing order is not a session: its row stands in for the sign-in it was kept or
last renewed from, and until now nothing told it that sign-in had been ended.

`accounts.sessions_ended_at` is written by those two routes and by nothing else. It is the latest
moment any session they ended was made: the removal's own time, or a session's `created_at` where
a clock had put one later. Null until one of them runs.

`agent_orders.session_created_at` is when the session that kept or last renewed the order was
made, as `sessions.created_at` holds it. A session's row goes a day after it ends, so the order
keeps the time itself. An order whose time is at or before the account's mark is held, in every
organization, until its author renews it from a session made after the removal.

Rows already there take the later of their keep and their last renewal: that session was made no
later than then, so no removal that follows can miss one. `agent_orders` is behind forced
row-level security with no owner bypass, so the rows are written one organization at a time.

Expand only. `9dd003edc208` already recorded that v1.7.1's image reads this schema: that image
does not name `agent_orders`, and it reads `accounts` by the columns it knows, so the stamp is not
written again. Downgrade drops both columns; an order then stands as it did before.

Revision ID: 9bb667a3084a
Revises: 0eb88cf89c29
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op

revision = "9bb667a3084a"
down_revision = "0eb88cf89c29"
branch_labels = None
depends_on = None

# The session an order was kept or last renewed from was made before that keep or renewal.
FROM_THE_KEEP_OR_THE_LAST_RENEWAL = (
    "UPDATE agent_orders SET session_created_at = coalesce(renewed_at, created_at) WHERE session_created_at IS NULL"
)


def _for_each_tenant(statement: str) -> None:
    """Walk `tenants`, which is outside the policy set, and bind each in turn: an unbound
    connection raises on `agent_orders` instead of updating no rows."""
    bind = op.get_bind()
    for tenant_id in bind.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        bind.execute(sa.text("SELECT set_config('looninspect.tenant_id', :tid, true)"), {"tid": str(tenant_id)})
        bind.execute(sa.text(statement))


def upgrade():
    op.add_column("accounts", sa.Column("sessions_ended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_orders", sa.Column("session_created_at", sa.DateTime(timezone=True), nullable=True))
    _for_each_tenant(FROM_THE_KEEP_OR_THE_LAST_RENEWAL)
    op.alter_column("agent_orders", "session_created_at", nullable=False)


def downgrade():
    op.drop_column("agent_orders", "session_created_at")
    op.drop_column("accounts", "sessions_ended_at")

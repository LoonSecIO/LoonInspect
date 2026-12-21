"""Retain the original summary destination and model and preserve manual selection (#1237).

Expand only. A 1.8 receipt cannot prove where a request went, even when a card
still has the same model name. Leave those rows untouched and the new fields
unknown. An older writer gets the same manual defaults as an upgraded row.
Downgrade drops only the new attribution and Automatic selections.

Revision ID: a1237d35c410
Revises: 0eb88cf89c29
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "a1237d35c410"
down_revision = "0eb88cf89c29"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("inventory_summary_settings", "inventory_summary_jobs"):
        op.add_column(table, sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("inventory_summary_jobs", sa.Column("destination_id", sa.String(64), nullable=True))
    op.add_column("device_history_points", sa.Column("summary_model", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("device_history_points", "summary_model")
    op.drop_column("inventory_summary_jobs", "destination_id")
    op.drop_column("inventory_summary_jobs", "automatic")
    op.drop_column("inventory_summary_settings", "automatic")

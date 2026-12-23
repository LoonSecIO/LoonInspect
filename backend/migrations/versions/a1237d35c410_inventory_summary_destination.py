"""Retain the original summary destination and model and preserve manual selection (#1237).

Expand only, and the first migration since v1.8.0, so it records that v1.8.0's image
reads this schema (docs/BRANCHING.md §1.1): that image never names the new columns, and
the rows it writes take the same manual defaults as an upgraded row.

A 1.8 receipt cannot prove where a request went, even when a card still has the same
model name. Leave those rows untouched and the new fields unknown. Downgrade drops only
the new attribution and Automatic selections, and puts back the v1.7.1 stamp that
`9dd003edc208` wrote.

Revision ID: a1237d35c410
Revises: 6623d3a24b2f
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "a1237d35c410"
down_revision = "6623d3a24b2f"
branch_labels = None
depends_on = None

MIN_READABLE_RELEASE = "v1.8.0"
# release-note: Adds four summary columns; v1.8.0 is the rollback floor. Earlier releases need their backup.
_PREVIOUS_RELEASE = "v1.7.1"


def upgrade() -> None:
    for table in ("inventory_summary_settings", "inventory_summary_jobs"):
        op.add_column(table, sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("inventory_summary_jobs", sa.Column("destination_id", sa.String(64), nullable=True))
    op.add_column("device_history_points", sa.Column("summary_model", sa.String(200), nullable=True))
    op.execute(f"UPDATE schema_release SET min_readable_release = '{MIN_READABLE_RELEASE}' WHERE id = 1")


def downgrade() -> None:
    op.execute(f"UPDATE schema_release SET min_readable_release = '{_PREVIOUS_RELEASE}' WHERE id = 1")
    op.drop_column("device_history_points", "summary_model")
    op.drop_column("inventory_summary_jobs", "destination_id")
    op.drop_column("inventory_summary_jobs", "automatic")
    op.drop_column("inventory_summary_settings", "automatic")

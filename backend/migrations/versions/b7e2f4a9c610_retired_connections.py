"""A connection can be retired: no longer read, its credentials removed, its Macs' history kept (#1361).

Expand only, and the first migration since v1.9.0, so it records that v1.9.0's image reads this schema. That image never
reads the column: a retired connection is an inactive one with no credentials there, and its Macs are listed again.
Downgrade drops the column and puts back the stamp a1237d35c410 recorded.
"""

import sqlalchemy as sa
from alembic import op

revision = "b7e2f4a9c610"
down_revision = "a1237d35c410"
branch_labels = None
depends_on = None

MIN_READABLE_RELEASE = "v1.9.0"
_PREVIOUS_RELEASE = "v1.8.0"


def upgrade() -> None:
    op.add_column("mdm_connections", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(f"UPDATE schema_release SET min_readable_release = '{MIN_READABLE_RELEASE}' WHERE id = 1")


def downgrade() -> None:
    op.execute(f"UPDATE schema_release SET min_readable_release = '{_PREVIOUS_RELEASE}' WHERE id = 1")
    op.drop_column("mdm_connections", "retired_at")

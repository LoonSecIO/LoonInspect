"""Store EA descriptions beside observation span labels."""

import sqlalchemy as sa
from alembic import op

revision = "b975d4e2a016"
down_revision = "f9791a2b3c4d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("observation_spans", sa.Column("description", sa.String(1024), nullable=True))


def downgrade() -> None:
    op.drop_column("observation_spans", "description")

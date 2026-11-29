"""Remember Jamf group catalog read outcomes per connection and kind."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c982aa736e92"
down_revision = "b975d4e2a016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mdm_connections", sa.Column("group_catalog_status", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("mdm_connections", "group_catalog_status")

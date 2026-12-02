"""Record when an existing factor verified a session.

Existing sessions have no recorded proof. Their owners can sign in again with an enrolled
factor when policy requires recent verification for a factor change.
"""

import sqlalchemy as sa
from alembic import op

revision = "d958f3a7c2b2"
down_revision = "c955b7a2d4e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("factor_verified_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("sessions", "factor_verified_at")

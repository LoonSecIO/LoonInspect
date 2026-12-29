"""Record the release that CI verifies can still read the Ask schema.

The v1.10.0 tag landed after the Ask migration was tested. A separate step
also corrects databases that already applied c6ba38472a19 from main.
"""

from alembic import op

revision = "d8c5021a761b"
down_revision = "c6ba38472a19"
branch_labels = None
depends_on = None

MIN_READABLE_RELEASE = "v1.10.0"
_PREVIOUS_RELEASE = "v1.9.1"


def upgrade() -> None:
    op.execute(f"UPDATE schema_release SET min_readable_release = '{MIN_READABLE_RELEASE}' WHERE id = 1")


def downgrade() -> None:
    op.execute(f"UPDATE schema_release SET min_readable_release = '{_PREVIOUS_RELEASE}' WHERE id = 1")

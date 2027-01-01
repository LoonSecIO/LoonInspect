"""An installed app's long version string, and the corpus key formed from both of its strings.

Two nullable columns on `installed_apps`, no default and no index, so the change is to the catalog
alone and takes no time on a large fleet. Nothing is backfilled: the next read of each Mac fills its
rows (`app.mdm.service.process_sync`), and until then each is asked about by its short version, as
before. v1.10.0 neither reads nor writes them, so the stamp d8c5021a761b left still holds.
"""

import sqlalchemy as sa
from alembic import op

revision = "f4b7c9d2e816"
down_revision = "d8c5021a761b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("installed_apps", sa.Column("bundle_version", sa.String(length=64), nullable=True))
    op.add_column("installed_apps", sa.Column("key_exact", sa.String(length=67), nullable=True))


def downgrade() -> None:
    op.drop_column("installed_apps", "key_exact")
    op.drop_column("installed_apps", "bundle_version")

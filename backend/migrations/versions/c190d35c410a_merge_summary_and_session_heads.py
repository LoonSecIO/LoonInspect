"""Join the session and inventory summary migrations for 1.9.0.

Both revisions extend the same parent independently. Keep their identities
so an installation that applied either one runs only the missing upgrade.
"""

revision = "c190d35c410a"
down_revision = ("9bb667a3084a", "a1237d35c410")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

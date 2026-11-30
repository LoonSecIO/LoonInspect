"""Converge the published main and historical passkey schemas.

A legacy feature installation reaches this revision by merging its actual branches (env.py).
A new installation arrives on the linear main lineage. Both have the same physical schema.
"""

revision = "f958d63e1b20"
down_revision = "e9581b8d902a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

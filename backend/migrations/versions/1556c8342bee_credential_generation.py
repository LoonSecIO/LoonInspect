"""accounts / sessions / api_tokens.credential_generation: containment ends what is being minted too

Disabling an account, an administrator's password reset and a password change revoke with one
`UPDATE … WHERE revoked_at IS NULL`, which sees only the credentials committed before it ran. A
sign-in that accepted the old password, or a token mint or tenant switch that authenticated before
the containment, commits its row afterwards and kept working. Now the account carries a generation
that each of those bumps, every session and token carries the generation it was minted under, and
authentication refuses one whose generation is not the account's.

Existing rows backfill to 0 on all three tables, which is correct rather than convenient: nothing
has been contained under this scheme yet, so every live credential stays live and every revoked one
stays revoked by `revoked_at`.

Expand only, and the first migration since v1.5.1, so it records that v1.5.1's image reads this
schema: that image never reads the new columns, and the rows it writes take the default. A session
it mints while an upgraded account has a later generation is refused once the newer image is back,
which is the safe direction. Downgrade drops the columns and puts back the v1.3.0 stamp the
migrations before it recorded.

Revision ID: 1556c8342bee
Revises: d1044b7e1c30
Create Date: 2026-12-09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "1556c8342bee"
down_revision = "d1044b7e1c30"
branch_labels = None
depends_on = None

MIN_READABLE_RELEASE = "v1.5.1"
# release-note: Additive credential columns; v1.5.1 is the rollback floor. Earlier releases need their backup.
_PREVIOUS_RELEASE = "v1.3.0"

_TABLES = ("accounts", "sessions", "api_tokens")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("credential_generation", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.execute(f"UPDATE schema_release SET min_readable_release = '{MIN_READABLE_RELEASE}' WHERE id = 1")


def downgrade() -> None:
    op.execute(f"UPDATE schema_release SET min_readable_release = '{_PREVIOUS_RELEASE}' WHERE id = 1")
    for table in reversed(_TABLES):
        op.drop_column(table, "credential_generation")

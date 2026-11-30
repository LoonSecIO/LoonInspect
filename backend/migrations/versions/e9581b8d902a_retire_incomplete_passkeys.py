"""Retire credentials left without their verification material by an earlier downgrade.

Revision ID: e9581b8d902a
Revises: d958f3a7c2b1
"""

import sqlalchemy as sa
from alembic import op

revision = "e9581b8d902a"
down_revision = "d958f3a7c2b1"
branch_labels = None
depends_on = None

_INCOMPLETE = """provider = 'webauthn' AND
    (COALESCE(octet_length(credential_id), 0) = 0 OR COALESCE(octet_length(public_key), 0) = 0 OR COALESCE(rp_id, '') = '')"""


def upgrade() -> None:
    bind = op.get_bind()
    previous = bind.scalar(sa.text("SELECT current_setting('looninspect.tenant_id', true)"))
    scope = sa.text("SELECT set_config('looninspect.tenant_id', :tenant, true)")
    for tenant in bind.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        bind.execute(scope, {"tenant": str(tenant)})
        bind.execute(
            sa.text(
                "UPDATE sessions SET identity_id = NULL, revoked_at = COALESCE(revoked_at, now()) "
                f"WHERE identity_id IN (SELECT id FROM auth_identities WHERE {_INCOMPLETE})"
            )
        )
        # A password session that added a key still references its password identity. On affected accounts
        # there is no record of which key this session added, so require a fresh sign-in.
        bind.execute(
            sa.text(
                "UPDATE sessions SET revoked_at = now() WHERE auth_method = 'password+passkey' AND revoked_at IS NULL "
                f"AND account_id IN (SELECT account_id FROM auth_identities WHERE {_INCOMPLETE})"
            )
        )
        bind.execute(sa.text(f"DELETE FROM auth_identities WHERE {_INCOMPLETE}"))
    bind.execute(scope, {"tenant": previous or ""})


def downgrade() -> None:
    # The older schema accepts this state. Lost public keys cannot be reconstructed.
    pass

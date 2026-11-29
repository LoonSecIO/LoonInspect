"""Sensitive text is keyed by the kind of thing that owns it (#976).

`sensitive_text` held one current body per tenant, connection and `subject_id`. Jamf numbers its
objects per kind, so extension attribute definition 5 and script 5 on one connection would have
been one row, each overwriting the other. `subject_kind` joins the key before any collector writes.

Additive: one column, and the primary key rebuilt around it. No release holds this table. It was
created on 2026-11-28 and nothing writes to it yet, so a row found here can only be an extension
attribute definition's and is given that kind. Downgrade drops the column and restores the
three-column key. That fails where two kinds share a subject id; clear the newer kind's rows first.

Revision ID: 622130a0fbaf
Revises: e985aa01ef12
Create Date: 2026-11-28
"""

import sqlalchemy as sa
from alembic import op

revision = "622130a0fbaf"
down_revision = "e985aa01ef12"
branch_labels = None
depends_on = None

def upgrade() -> None:
    kind = sa.Column("subject_kind", sa.String(64), nullable=False, server_default="extension_attribute_definition")
    op.add_column("sensitive_text", kind)
    op.alter_column("sensitive_text", "subject_kind", server_default=None)
    op.drop_constraint("sensitive_text_pkey", "sensitive_text", type_="primary")
    op.create_primary_key(
        "sensitive_text_pkey", "sensitive_text", ["tenant_id", "mdm_connection_id", "subject_kind", "subject_id"]
    )


def downgrade() -> None:
    op.drop_constraint("sensitive_text_pkey", "sensitive_text", type_="primary")
    op.drop_column("sensitive_text", "subject_kind")
    op.create_primary_key("sensitive_text_pkey", "sensitive_text", ["tenant_id", "mdm_connection_id", "subject_id"])

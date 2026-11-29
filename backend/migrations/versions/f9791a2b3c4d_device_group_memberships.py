"""Project current Mac group IDs, including known-empty observations (#979)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "f9791a2b3c4d"
down_revision = "622130a0fbaf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tenant = "current_setting('looninspect.tenant_id')::uuid"
    op.create_table(
        "device_group_memberships",
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True,
                  server_default=sa.text(tenant)),
        sa.Column("mdm_connection_id", sa.Integer(), sa.ForeignKey("mdm_connections.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("subject_id", sa.String(255), primary_key=True),
        sa.Column("group_ids", ARRAY(sa.Text()), nullable=False),
    )
    op.execute("ALTER TABLE device_group_memberships ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE device_group_memberships FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON device_group_memberships USING (tenant_id = {tenant}) WITH CHECK (tenant_id = {tenant})")
    op.execute("""
        DO $$ DECLARE owner uuid;
        BEGIN
          FOR owner IN SELECT id FROM tenants LOOP
            PERFORM set_config('looninspect.tenant_id',owner::text,true);
            INSERT INTO device_group_memberships (mdm_connection_id, subject_id, group_ids)
            SELECT s.mdm_connection_id, s.subject_id, ARRAY(
                SELECT DISTINCT e.body->>'groupId'
                FROM jsonb_array_elements_text(m.entry_digests) d(digest)
                JOIN observation_entries e ON e.digest=d.digest AND e.kind='group_membership'
                WHERE e.body->>'groupId' IS NOT NULL ORDER BY 1
            )
            FROM observation_spans s JOIN observation_sections m
              ON m.digest=s.section_digests->>'group_memberships' AND m.section='group_memberships'
            WHERE s.subject_kind='computer' AND s.is_current;
          END LOOP;
        END $$;
    """)


def downgrade() -> None:
    op.drop_table("device_group_memberships")

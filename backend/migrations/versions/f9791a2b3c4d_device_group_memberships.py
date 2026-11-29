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
          ledger_owner name := pg_get_userbyid((SELECT relowner FROM pg_class WHERE oid='observation_spans'::regclass));
          prior_tenant text := current_setting('looninspect.tenant_id', true);
          needs_binding boolean := row_security_active('observation_spans');
        BEGIN
          FOR owner IN SELECT id FROM tenants LOOP
            IF needs_binding THEN
              PERFORM set_config('looninspect.tenant_id',owner::text,true);
            END IF;
            INSERT INTO device_group_memberships (tenant_id, mdm_connection_id, subject_id, group_ids)
            SELECT s.tenant_id, s.mdm_connection_id, s.subject_id, ARRAY(
                SELECT DISTINCT e.body->>'groupId'
                FROM jsonb_array_elements_text(m.entry_digests) d(digest)
                JOIN observation_entries e ON e.tenant_id=s.tenant_id AND e.digest=d.digest AND e.kind='group_membership'
                WHERE e.body->>'groupId' IS NOT NULL ORDER BY 1
            )
            FROM observation_spans s JOIN observation_sections m
              ON m.tenant_id=s.tenant_id AND m.digest=s.section_digests->>'group_memberships' AND m.section='group_memberships'
            WHERE s.tenant_id=owner AND s.subject_kind='computer' AND s.is_current;
          END LOOP;
          IF needs_binding THEN
            PERFORM set_config('looninspect.tenant_id',prior_tenant,true);
          END IF;
          -- Startup and restore use the ledger owner. An admin upgrade must leave the projection with that same role.
          IF ledger_owner <> current_user THEN
            EXECUTE format('ALTER TABLE device_group_memberships OWNER TO %I', ledger_owner);
          END IF;
        END $$;
    """)


def downgrade() -> None:
    op.drop_table("device_group_memberships")

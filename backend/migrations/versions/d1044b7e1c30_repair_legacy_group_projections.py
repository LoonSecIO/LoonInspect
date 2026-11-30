"""Remove group IDs synthesized by legacy projection writers from malformed JSON."""

import hashlib
import json
from decimal import Decimal

import sqlalchemy as sa
from alembic import op

revision = "d1044b7e1c30"
down_revision = "c1044a7e1b20"
branch_labels = None
depends_on = None

# Python's v0 encoder writes floats below 1e16 with a decimal point if they are
# whole numbers. From 1e16 on, its exponent form can become integer text in JSONB.
# The ordinary short integer IDs (including padded strings) need no evidence reads.
_CANDIDATES = sa.text("""
    SELECT p.tenant_id, p.mdm_connection_id, p.subject_id, s.id AS span_id, p.group_ids, suspect.ids,
        (SELECT jsonb_agg(jsonb_build_array(e.digest, e.body))
         FROM jsonb_array_elements_text(m.entry_digests) d(digest)
         JOIN observation_entries e ON e.tenant_id = m.tenant_id AND e.digest = d.digest
         WHERE e.kind = 'group_membership' AND e.body->>'groupId' = ANY(suspect.ids)
             AND jsonb_typeof(e.body->'groupId') IN ('string', 'number')) AS sightings
    FROM device_group_memberships p
    JOIN observation_spans s USING (tenant_id, mdm_connection_id, subject_id)
    JOIN observation_sections m ON m.tenant_id = s.tenant_id AND m.digest = s.section_digests->>'group_memberships'
        AND m.section = 'group_memberships'
    CROSS JOIN LATERAL (
        SELECT array_agg(id) AS ids FROM unnest(p.group_ids) g(id) WHERE id !~ '^-?[0-9]{1,16}$'
    ) suspect
    WHERE p.tenant_id = :tenant AND s.subject_kind = 'computer' AND s.is_current
        AND s.group_memberships_complete IS NULL AND suspect.ids IS NOT NULL
    ORDER BY p.mdm_connection_id, p.subject_id
""")

# Ingest closes this span before writing its next projection. If it wins the lock,
# PostgreSQL rechecks is_current and discards our stale repair, even for identical text arrays.
_REPAIR = sa.text("""
    WITH current_span AS (
        SELECT id FROM observation_spans WHERE tenant_id = :tenant AND id = :span_id
            AND is_current AND group_memberships_complete IS NULL FOR UPDATE
    )
    UPDATE device_group_memberships p SET group_ids = :keep FROM current_span
    WHERE p.tenant_id = :tenant AND p.mdm_connection_id = :connection AND p.subject_id = :subject
        AND p.group_ids = :original
""")


def _integer_digest(body):
    # Freeze the v0 entry recipe: groupName is a label outside the hashed body.
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload = "loon.jamf.observation\x1fv0\x1fentry:group_membership\x1f" + canonical
    return "v0:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _exponent_spelling(number):
    """The v0 float that could have produced this JSONB integer, if there is one."""
    if type(number) is not int or abs(number) < 10**16:
        return None
    try:
        value = float(number)
    except OverflowError:
        return None
    return value if Decimal(repr(value)) == number else None


def _integer_confirmed(digest, body):
    if _exponent_spelling(body["groupId"]) is None or _integer_digest(body) == digest:
        return True
    # The only other v0 field is smartGroup. A numeric flag can lose its exponent
    # spelling too. Replay that scalar with the group ID held fixed as an integer.
    flag = _exponent_spelling(body.get("smartGroup"))
    return flag is not None and _integer_digest(body | {"smartGroup": flag}) == digest


def upgrade() -> None:
    db = op.get_bind()
    bind_tenant = sa.text("SELECT set_config('looninspect.tenant_id', :tenant, true)")
    prior = db.scalar(sa.text("SELECT current_setting('looninspect.tenant_id', true)"))
    for tenant in db.scalars(sa.text("SELECT id FROM tenants ORDER BY id")).all():
        db.execute(bind_tenant, {"tenant": str(tenant)})
        with db.execute(_CANDIDATES.execution_options(yield_per=64), {"tenant": tenant}) as rows:
            for row in rows:
                unverified = set(row.ids)
                for digest, body in row.sightings or ():
                    gid = body["groupId"]
                    if (isinstance(gid, str) and gid.strip()) or (type(gid) is int and _integer_confirmed(digest, body)):
                        unverified.discard(str(gid))
                if unverified:
                    db.execute(
                        _REPAIR,
                        {
                            "tenant": tenant,
                            "connection": row.mdm_connection_id,
                            "subject": row.subject_id,
                            "span_id": row.span_id,
                            "original": row.group_ids,
                            "keep": [gid for gid in row.group_ids if gid not in unverified],
                        },
                    )
    db.execute(bind_tenant, {"tenant": prior})


def downgrade() -> None:
    # Older readers can use the corrected projection. The original observations are still intact.
    pass

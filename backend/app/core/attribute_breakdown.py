"""Aggregate current answers in PostgreSQL; only the returned buckets leave the database."""

import json
import re

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import JSONB

from app.changes.policy import EffectivePolicy
from app.core.attribute_ranges import value_relations
from app.core.attribute_registry import ea_chartable, inventory_attributes, visible_definitions
from app.core.attribute_values import answer_members, current_answers
from app.core.device_scope import scoped_devices
from app.core.group_membership import group_rows
from app.models.schema import ChangePolicy, ObservationSection, ObservationSpan


class Bucket(BaseModel):
    value: str | bool | int | float
    count: int
    filterValue: str | None = None  # Omitted for ordinary values. Null means no exact text predicate.


class RangeBucket(BaseModel):
    lower: int | str = Field(alias="from")
    to: int | str
    count: int


class Breakdown(BaseModel):
    rows: list[Bucket | RangeBucket]
    unparsed: int
    noValue: int
    notReported: int
    total: int
    otherValues: int
    otherDevices: int
    multiValued: bool
    unique: bool
    distinctCount: int


# DISTINCT removes repeated answers on the same Mac before counting. A Mac with
# two omitted values contributes only once to otherDevices.
_SUMMARY = """
    WITH {relations}, coverage AS (
        SELECT count(*) AS total, count(answer) AS reported, (SELECT count(DISTINCT id) FROM members) AS answered
        FROM attribute_answers
    ), counts AS (
        SELECT value, count(*) AS n FROM bucket_members GROUP BY value
    ), choices AS (
        SELECT jsonb_array_elements(CAST(:choices AS jsonb)) AS value
    ), spellings AS (
        SELECT DISTINCT value, value #>> '{{}}' AS spelling FROM members WHERE NOT :ranged
        UNION SELECT value, value #>> '{{}}' FROM choices
    ), filters AS (
        SELECT value, CASE WHEN count(*) = 1 AND max(kinds) = 1 THEN min(spelling) END AS token
        FROM (SELECT *, count(*) OVER (PARTITION BY spelling) AS kinds FROM spellings) typed
        GROUP BY value
    ), ranked AS (
        SELECT value, coalesce(n, 0) AS n, choices.value IS NOT NULL AS configured,
            row_number() OVER (ORDER BY n DESC NULLS LAST, value) AS rank
        FROM counts FULL JOIN choices USING (value)
    ), shown AS (
        SELECT value, n FROM ranked WHERE :show AND (:ranged OR rank <= :limit OR configured)
    )
    SELECT jsonb_build_object(
        'rows', coalesce((SELECT jsonb_agg(
                    (CASE WHEN :ranged THEN value ELSE jsonb_build_object('value', value) END)
                    || jsonb_build_object('count', n)
                    || CASE WHEN NOT :ranged AND (token IS NULL OR jsonb_typeof(value) = 'number')
                            THEN jsonb_build_object('filterValue', token) ELSE '{{}}'::jsonb END
                    ORDER BY CASE WHEN NOT :ranged THEN n END DESC, value)
                  FROM shown LEFT JOIN filters USING (value)), '[]'::jsonb),
        'unparsed', {unparsed},
        'total', total,
        'notReported', total - CASE WHEN :ea THEN reported ELSE answered END,
        'noValue', CASE WHEN :ea THEN reported - answered ELSE 0 END,
        'unique', CAST(:unique AS boolean),
        'distinctCount', (SELECT count(DISTINCT value) FROM members),
        'multiValued', EXISTS (SELECT id FROM members GROUP BY id HAVING count(*) > 1),
        'otherValues', (SELECT count(*) FROM ranked WHERE :show AND NOT :ranged AND rank > :limit AND NOT configured),
        'otherDevices', (SELECT count(DISTINCT bucket_members.id) FROM bucket_members JOIN ranked USING (value)
                          WHERE :show AND NOT :ranged AND rank > :limit AND NOT configured)
    ) AS result FROM coverage
"""


async def chart_policy(db, key):
    """Resolve only this registry key. Hide quarantined and foreign definitions identically."""
    if key.startswith("field:"):
        for field in inventory_attributes(EffectivePolicy()):
            if field.key == key:
                return field.chartable, field.dataType, None
    group = re.fullmatch(r"group:([1-9][0-9]{0,9}):(.+)", key)
    if group and int(group[1]) <= 2147483647:
        query = group_rows().where(ObservationSpan.mdm_connection_id == int(group[1]), ObservationSpan.subject_id == group[2])
        if await db.scalar(query.with_only_columns(ObservationSpan.id)) is not None:
            return True, "string", ["in", "not_in", "unknown"]
    match = re.fullmatch(r"ea:([1-9][0-9]{0,9}):(.+)", key)
    if match and (connection := int(match[1])) <= 2147483647:
        definition = visible_definitions().where(
            ObservationSpan.mdm_connection_id == connection, ObservationSpan.subject_id == match[2]
        )
        row = (await db.execute(definition)).one_or_none()
        if row is not None:
            settings = await db.scalar(select(ChangePolicy.overrides)) or {}
            if not ea_chartable(settings, key):
                raise HTTPException(
                    403, "Value charts are off for this extension attribute. Ask an admin to review its chart setting."
                )
            _, _, _, declared = row
            options = await db.scalar(definition.with_only_columns(ObservationSection.body["inputType"]))
            data_type = declared.lower() if declared else None
            if data_type == "date_time":
                data_type = "date"
            if isinstance(options, dict) and str(options.get("type")).upper() == "POPUP":
                choices = options.get("popupChoices")
                choices = choices if isinstance(choices, list) else []
                return True, data_type, sorted({choice for choice in choices if isinstance(choice, str) and choice})
            return True, data_type, None
    raise HTTPException(404, f"Unknown attribute '{key}'. Check its key in the attribute registry.")


async def breakdown(db, key, scope, limit, exact=False):
    chartable, data_type, choices = await chart_policy(db, key)
    ranged = chartable and data_type in {"integer", "date"} and choices is None and not exact
    relations, unparsed = value_relations(data_type if chartable else None, ranged)
    answers = current_answers(scoped_devices(scope), key).cte("attribute_answers")
    members = answer_members(answers).cte("members")
    summary = text(_SUMMARY.format(relations=relations, unparsed=unparsed)).columns(result=JSONB).subquery()
    result = await db.scalar(
        select(summary.c.result).add_cte(members),
        {
            "choices": json.dumps(choices or []),
            "ranged": ranged,
            "limit": limit,
            "show": chartable,
            "ea": key.startswith("ea:"),
            "unique": not chartable,
        },
    )
    if ranged and data_type == "integer":
        # Preserve decimal labels when a browser parses the JSON response.
        for row in result["rows"]:
            for bound in ("from", "to"):
                if abs(row[bound]) > 2**53 - 1:
                    row[bound] = str(row[bound])
    return result

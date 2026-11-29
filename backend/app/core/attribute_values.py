"""Current per-Mac attribute answers shared by breakdowns and device-list consumers."""

from sqlalchemy import and_, case, column, func, literal, select, true
from sqlalchemy.dialects.postgresql import JSONB

from app.core.group_membership import membership_answers
from app.mdm.jamf.contract import SUBJECT_COMPUTER
from app.models.schema import DeviceExtensionAttribute, ObservationSection, ObservationSpan


def current_answers(population, key: str):
    """One row per scoped Mac. SQL NULL means unreported; an empty EA array is reported."""
    devices = population.c
    if key.startswith("group:"):
        _, connection, group = key.split(":", 2)
        return membership_answers(population, int(connection), group)
    if key.startswith("ea:"):
        _, connection, definition = key.split(":", 2)
        ea = DeviceExtensionAttribute
        return select(devices.id, ea.values.label("answer")).select_from(
            population.outerjoin(
                ea, and_(devices.mdm_connection_id == int(connection), ea.device_id == devices.id, ea.definition_id == definition)
            )
        )
    section, *path = key.removeprefix("field:").split(".")
    span, content = ObservationSpan, ObservationSection
    return select(devices.id, content.body[tuple(path)].label("answer")).select_from(
        population.outerjoin(
            span,
            and_(
                span.mdm_connection_id == devices.mdm_connection_id,
                span.subject_id == devices.external_id,
                span.subject_kind == SUBJECT_COMPUTER,
                span.is_current,
            ),
        ).outerjoin(content, and_(content.section == section, content.digest == span.section_digests[section].astext))
    )


def answer_members(answers):
    """Distinct nonempty JSON values per Mac, preserving types for chart rows and scope predicates."""
    answer = answers.c.answer
    array = case((func.jsonb_typeof(answer) == "array", answer), else_=func.jsonb_build_array(answer))
    elements = func.jsonb_array_elements(array).table_valued(column("value", JSONB))
    value = elements.c.value
    return (
        select(answers.c.id, value)
        .distinct()
        .select_from(answers.join(elements, true()))
        .where(value != literal(None, JSONB), value != literal("", JSONB))
    )

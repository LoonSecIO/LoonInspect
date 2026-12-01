"""From one Mac's extension attribute to the groups whose criteria name it.

Spike prototype for #1076 (`docs/spikes/explain-ea-to-policy-scope.md`); not the shipped
shape. A reverse lookup over what 1.5.1 already collects: the smart-group definitions of
the Mac's own Jamf connection and the membership Jamf reported for the Mac. Jamf alone
evaluates criteria, so nothing here decides membership: a clause is shown beside the Mac's
value and beside what Jamf listed. Policy scope is not collected, so every chain stops at
the group and says so.

The criterion, nested-group and name-resolution rules are `explain_group`'s, called rather
than copied: a group counts as referencing the attribute only where `_criterion_facts`
resolved a criterion name to this definition, unambiguously, on this connection.
"""

import re
from dataclasses import replace

from sqlalchemy import select

from app.ai.explain_evidence import Fact, Reference
from app.core.attribute_registry import visible_definitions
from app.core.attribute_scope import display_values
from app.core.attribute_values import current_answers
from app.core.device_scope import scoped_devices
from app.core.device_scope_queries import prepare_scope, scoped_read
from app.core.explain_attribute import attribute_facts
from app.core.explain_group import _criterion_facts, _current_named
from app.core.group_membership import group_rows, membership_answers
from app.mdm.jamf.contract import SUBJECT_COMPUTER_GROUP
from app.models.schema import MdmConnection, ObservationSection, ObservationSpan
from app.schemas.patch_plans import DeviceScope

# Both kinds carry no name and no literal: a count, an ordinal and Jamf's in / not_in / unknown.
FIELDS_BY_SOURCE = {"definitions": frozenset({"group_reference", "policy_scope"})}

GROUP_LIMIT = 10  # referencing groups read per click
LEAD_GROUPS = 2  # referencing groups named in the first view; the rest are evidence
NAME_CHARS = 64
POLICY_STOP = "LoonInspect does not collect policy scope, so what {groups} a Mac in scope for is not known."
_OBSERVED = re.compile(r"observed membership: (in|not_in|unknown)$")


def _short(text):
    text = " ".join(str(text).split())
    return text if len(text) <= NAME_CHARS else text[: NAME_CHARS - 1] + "…"


def _value_sentence(label, answer):
    members = display_values(answer)
    if members is None:
        return f"This Mac has not reported {_short(label)}."
    if not members:
        return f"This Mac reported no value for {_short(label)}."
    return f"This Mac's {_short(label)} is {_short(', '.join(str(member) for member in members))}."


async def _candidates(db, conn, label):
    """Current, not departed smart groups on this connection with a criterion of this name."""
    span, body = ObservationSpan, ObservationSection.body
    named = group_rows(span.subject_id, span.label, body["criteria"]).where(
        span.mdm_connection_id == conn, body["criteria"].contains([{"name": label}])
    )
    rows = (await db.execute(named.order_by(span.label, span.subject_id).limit(GROUP_LIMIT + 1))).all()
    labels = [row.label for row in rows if row.label]
    here = set(await db.scalars(_current_named(conn, SUBJECT_COMPUTER_GROUP, labels))) if labels else set()
    return [row for row in rows if row.subject_id in here]


async def _outer_groups(db, pop, conn, inner_id, inner_label):
    """One step outwards: groups that require membership of `inner`, as `_nested_group` resolved it."""
    span, body = ObservationSpan, ObservationSection.body
    clause = [{"name": "Computer Group", "value": inner_label, "searchType": "member of"}]
    rows = await db.execute(
        group_rows(span.subject_id, span.label, body["criteria"])
        .where(span.mdm_connection_id == conn, body["criteria"].contains(clause), span.subject_id != inner_id)
        .order_by(span.label, span.subject_id)
        .limit(GROUP_LIMIT)
    )
    inner = Reference("group", f"group:{conn}:{inner_id}")
    found = []
    for gid, label, criteria in rows.all():
        ref = Reference("group", f"group:{conn}:{gid}")
        steps = await _criterion_facts(db, pop, conn, criteria, ref)
        if any(fact.kind == "nested_membership" and fact.reference == inner for fact in steps):
            state = await scoped_read(db, db.scalar(select(membership_answers(pop, conn, gid).subquery().c.answer)))
            found.append((gid, label or gid, ref, state))
    return found


async def group_relationships(db, pop, conn, key, label, answer):
    """Lead sentences for the first view, the name-free facts a model may read, and the evidence behind both."""
    attribute = Reference("attribute", key)
    lead = [Fact("lead", label, _value_sentence(label, answer), attribute)]
    relations, evidence = [], []
    catalog = await db.scalar(select(MdmConnection.group_catalog_status).where(MdmConnection.id == conn)) or {}
    definitions_read = catalog.get("smart") in ("observed", "empty")
    complete = definitions_read and catalog.get("census") == "complete"
    candidates = await _candidates(db, conn, label)
    truncated = len(candidates) > GROUP_LIMIT
    links = []
    for gid, group_label, criteria in candidates[:GROUP_LIMIT]:
        ref = Reference("group", f"group:{conn}:{gid}")
        criteria = [item for item in criteria if isinstance(item, dict)] if isinstance(criteria, list) else []
        steps = await _criterion_facts(db, pop, conn, criteria, ref)
        # The group reader resolved a criterion name to this definition, on this connection.
        if not any(fact.kind == "criterion_field" and fact.reference == attribute for fact in steps):
            continue
        state = await scoped_read(db, db.scalar(select(membership_answers(pop, conn, gid).subquery().c.answer)))
        clauses = [f"{item.get('searchType')} {item.get('value')}" for item in criteria if item.get("name") == label]
        nested = []
        for position, item in enumerate(criteria, 1):
            step = next(
                (f for f in steps if f.kind == "nested_membership" and f.label.startswith(f"Criterion {position} ·")), None
            )
            observed = _OBSERVED.search(step.value) if step else None
            if observed and item.get("searchType") == "member of":
                nested.append((item.get("value"), observed[1]))
        links.append((gid, group_label or gid, ref, state, clauses, nested, steps))

    order = {"in": 0, "not_in": 1, "unknown": 2}
    links.sort(key=lambda link: (order.get(link[3], 3), link[1]))
    for number, (gid, group_label, ref, state, clauses, nested, steps) in enumerate(links, 1):
        name, tested = _short(group_label), "; ".join(_short(clause) for clause in clauses)
        if state == "in":
            sentence = f"Jamf lists it in {name}, whose criteria test this attribute ({tested})."
        elif state == "not_in":
            sentence = f"Jamf does not list it in {name}, whose criteria test this attribute ({tested})"
            missing = [child for child, observed in nested if observed == "not_in"]
            if missing:
                sentence += f" and also require membership of {_short(missing[0])}, where Jamf does not list this Mac"
            sentence += "."
        else:
            sentence = (
                f"{name} tests this attribute ({tested}), but the last inventory read "
                "does not show whether Jamf lists this Mac in it."
            )
        outer = await _outer_groups(db, pop, conn, gid, group_label) if state == "in" else []
        if number <= LEAD_GROUPS:
            lead.append(Fact("lead", group_label, sentence, ref))
            for _, outer_label, outer_ref, outer_state in outer:
                if outer_state == "in":
                    through = f"Jamf also lists it in {_short(outer_label)}, which requires membership of {name}."
                    lead.append(Fact("lead", outer_label, through, outer_ref))
        relations.append(
            Fact(
                "group_reference",
                f"{group_label} · Membership at last inventory",
                f"Referencing group {number} · criteria test this attribute; observed membership: {state}",
                ref,
                model_eligible=True,
            )
        )
        # Reader-only here: the group reader's values name "Criterion n" with no group, which
        # stops being unambiguous once two groups share one answer.
        evidence.extend(replace(step, label=f"{group_label} · {step.label}", model_eligible=False) for step in steps)
        for _, outer_label, outer_ref, outer_state in outer:
            through = f"Requires membership of {name}; observed membership: {outer_state}"
            evidence.append(Fact("group_indirect", f"{outer_label} · Membership at last inventory", through, outer_ref))

    if len(links) > LEAD_GROUPS:
        more = len(links) - LEAD_GROUPS
        lead.append(
            Fact("lead", "More groups", f"{more} more group{'s' if more > 1 else ''} test this attribute; see the evidence.")
        )
    if truncated:
        note = f"More than {GROUP_LIMIT} groups name this attribute; only the first {GROUP_LIMIT} by name were read."
        lead.append(Fact("lead", "Groups not read", note))
    if not definitions_read:
        note = (
            "Smart group definitions were not read at the last catalog pass, so groups that test this attribute may be missing."
        )
        lead.append(Fact("lead", "Group definitions", note))
    elif not complete:
        note = (
            "The last catalog pass could not confirm which groups still exist, so a group named here may since have been deleted."
        )
        lead.append(Fact("lead", "Group definitions", note))
    if links:
        groups = "that group puts" if len(links) == 1 else "those groups put"
        lead.append(Fact("lead", "Policy scope: not collected", POLICY_STOP.format(groups=groups)))
        relations.append(Fact("policy_scope", "Policy scope", "Not collected", model_eligible=True))
    elif candidates:
        note = (
            f"A group's criteria name an attribute called {_short(label)}, but that name does not resolve to "
            "this definition alone on this Jamf connection, so the reference is not attributed to it."
        )
        lead.append(Fact("lead", "Ambiguous criterion name", note))
    elif complete:
        lead.append(Fact("lead", "Groups", "No group collected from this Jamf connection tests this attribute."))
    return lead, relations, evidence


async def attribute_relationship_facts(db, device_id, key, settings, device_scope):
    """The attribute reader's facts with the group relationships around them."""
    facts = await attribute_facts(db, device_id, key, settings, device_scope)
    if not key.startswith("ea:") or "definitions" not in settings.sources:
        return facts
    scope = device_scope or DeviceScope()
    await scoped_read(db, prepare_scope(db, scope))
    selected = scoped_devices(scope)
    pop = select(selected).where(selected.c.id == device_id).subquery()
    mac = (await scoped_read(db, db.execute(select(pop)))).one_or_none()
    if mac is None:
        return facts
    conn, definition = mac.mdm_connection_id, key.split(":", 2)[2]
    span = ObservationSpan
    label = await db.scalar(
        visible_definitions().where(span.mdm_connection_id == conn, span.subject_id == definition).with_only_columns(span.label)
    )
    if not label or label == "Computer Group":
        return facts
    answer = await scoped_read(db, db.scalar(select(current_answers(pop, key).subquery().c.answer)))
    lead, relations, evidence = await group_relationships(db, pop, conn, key, label, answer)
    # Order is importance, for the reader and for a model's budget: the relationship first.
    return [*lead, *relations, *facts, *evidence]

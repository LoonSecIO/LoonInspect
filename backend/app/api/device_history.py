"""Bounded device history and up to twenty user/tenant slots; this read never invokes inference (#605)."""

import asyncio
import json
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import String, case, cast, exists, func, literal, select, tuple_, union_all
from sqlalchemy.dialects.postgresql import insert

from app.changes.derive import load_policy
from app.changes.policy import ENTRY_RULES, FIELD_RULES, is_system_app
from app.core.ai import ai_features_enabled
from app.core.auth import Principal, current_principal, require
from app.core.database import get_db
from app.core.permissions import Permission
from app.mdm.jamf.contract import has_group_id
from app.models.schema import Device, EventOutbox, InventorySummarySettings, ObservationEntry, ObservationSection
from app.models.schema import DeviceHistoryPoint as Point
from app.models.schema import DeviceHistoryPreference as Preference
from app.models.schema import InventorySummaryJob as Job
from app.models.schema import ObservationSpan as Span
from app.observations.history_capture import EXPIRED_PAUSED, EXPIRED_WAITING
from app.observations.read import aperture_sections
from app.summaries import dispatch
from app.summaries.evidence import digest
from app.summaries.service import awaiting_intake

router = APIRouter(prefix="/api/devices", tags=["device history"], dependencies=[Depends(require(Permission.DEVICE_READ))])
DEFAULTS = [
    "operating_system.version",
    "applications.count",
    "findings.total",
    "findings.critical",
    "disk_encryption.fileVault2Enabled",
    "security.firewallEnabled",
]
SCAN = 200  # The most earlier states one previous-value lookup reads, however long the history grows (#617).
# The most choices one point read ships. A Mac with thousands of applications has four choices per
# application, and every one went out with its sample: megabytes for each opening of the device page.
# `choicesTotal` counts them all, and `q` searches all of them, so none is out of reach.
CHOICES = 1000


class Selection(BaseModel):
    slots: list[str] = Field(max_length=20)
    point: str | None = Field(default=None, max_length=40)


async def device_for(db, device_id):
    device = await db.get(Device, device_id)
    if device is None:
        raise HTTPException(404, "Device not found")
    return device


def points_query(device):
    scope = [
        Span.mdm_connection_id == device.mdm_connection_id,
        Span.subject_kind == "computer",
        Span.subject_id == device.external_id,
    ]
    # Legacy inventory states remain readable without inventing past assessments.
    legacy = select(
        (literal("s:") + cast(Span.id, String)).label("key"),
        Span.id.label("span_id"),
        Span.first_observed_at.label("observed_at"),
        Span.first_collected_at.label("collected_at"),
        literal("inventory").label("kind"),
    ).where(*scope, ~exists(select(Point.id).where(Point.span_id == Span.id)))
    recorded = select(
        (literal("p:") + cast(Point.id, String)).label("key"),
        Point.span_id,
        Point.observed_at,
        Point.collected_at,
        case((Point.source_id.is_(None), "assessment"), else_="inventory").label("kind"),
    ).where(Point.device_id == device.id)
    return union_all(legacy, recorded).subquery()


async def point_for(db, device, key):
    query = points_query(device)
    row = (await db.execute(select(query).where(query.c.key == key))).mappings().first()
    if row is None:
        raise HTTPException(404, "Recorded observation not found for this device")
    span = await db.get(Span, row["span_id"])
    point = await db.get(Point, uuid.UUID(key[2:])) if key.startswith("p:") else None
    return row, span, point


def group_documents(rows):
    """The History Smart flag is one scalar per logical Jamf ID, including in old v0 sections."""
    groups = {}
    for row in rows:
        if has_group_id(row):
            groups.setdefault(str(row["groupId"]), []).append(row)
    result = []
    for gid, copies in groups.items():
        label = min((r["_label"] for r in copies if r.get("_label")), default=None)
        body = {"groupId": gid, "_label": label}
        flags = [r["smartGroup"] for r in copies if r.get("smartGroup") is not None]
        if flags and isinstance(flags[0], bool) and all(flag is flags[0] for flag in flags):
            body["smartGroup"] = flags[0]
        result.append(body)
    return result


async def documents(db, span, only=None, entries=None):
    """Each section's document; `only` reads one section, and `entries` keeps entry rows across calls (#617)."""
    if not span:
        return {}
    digests = [digest for name, digest in span.section_digests.items() if only in (None, name)]
    sections = (await db.scalars(select(ObservationSection).where(ObservationSection.digest.in_(digests)))).all()
    entries = {} if entries is None else entries
    entry_ids = {d for section in sections for d in (section.entry_digests or [])} - entries.keys()
    # Rows, not ORM objects: a Mac with thousands of applications loads as many entries, and
    # building an object for each held the event loop twice as long.
    columns = ObservationEntry.digest, ObservationEntry.body, ObservationEntry.label
    entries |= (
        {e.digest: e for e in (await db.execute(select(*columns).where(ObservationEntry.digest.in_(entry_ids)))).all()}
        if entry_ids
        else {}
    )
    docs = {
        s.section: (
            dict(s.body or {})
            if s.entry_digests is None
            else [{**entries[d].body, "_label": entries[d].label} for d in s.entry_digests if d in entries]
        )
        for s in sections
    }
    if "group_memberships" in docs:
        docs["group_memberships"] = group_documents(docs["group_memberships"])
    return docs


def path_value(body, path):
    for part in path.split("."):
        if not isinstance(body, dict) or part not in body:
            return None
        body = body[part]
    return body


def eligible(choice, policy):
    if choice["key"] == "observation.lastCheckIn":
        return True  # Observation context requested explicitly; not a change-log event.
    kind = choice.get("kind")
    if kind:
        if kind == "application" and choice.get("system") and not policy.system_apps_individually:
            return False
        if kind == "extension_attribute" and policy.extension_attribute_muted(choice["identity"].get("definitionId")):
            return False
        if kind == "group_membership" and policy.group_muted(choice["identity"].get("groupId")):
            return False
        return policy.entry_enabled(kind, "updated", choice["field"])
    if choice["key"] in ("applications.count", "findings.total", "findings.critical"):
        return all(policy.entry_enabled("application", op) for op in ("added", "removed"))
    return policy.field_enabled(choice["section"], choice["field"])


def entry_key(connection, kind, identity, field):
    return "entry:" + digest([connection, kind, identity, field])


def choices_for(docs, policy, connection_id):
    choices = {}
    choices["observation.lastCheckIn"] = {
        "key": "observation.lastCheckIn",
        "label": "Last check-in",
        "section": "general",
        "field": "lastCheckIn",
    }
    for rule in FIELD_RULES:
        if rule.section == "definition":
            continue
        choices[rule.key] = {"key": rule.key, "label": rule.label, "section": rule.section, "field": rule.field}
    for key, label in (
        ("applications.count", "Applications"),
        ("findings.total", "Open vulnerability findings"),
        ("findings.critical", "Critical findings"),
    ):
        choices[key] = {"key": key, "label": label, "section": "applications", "field": key.split(".")[1]}
    for rule in ENTRY_RULES:
        for body in docs.get(rule.section, []):
            identity = {k: body.get(k) for k in rule.identity}
            # Connection-local definition IDs must not identify an EA/group on another connector.
            connection = None if rule.kind == "application" else connection_id
            for field in rule.fields:
                key = entry_key(connection, rule.kind, identity, field.name)
                label = str(body.get("_label") or body.get("name") or body.get("username") or next(iter(identity.values())))
                choices[key] = {
                    "key": key,
                    "label": f"{label} · {field.label}",
                    "section": rule.section,
                    "field": field.name,
                    "kind": rule.kind,
                    "identity": identity,
                    "connectionId": connection,
                    "system": is_system_app(body),
                    "preview": {k: v for k, v in body.items() if k != "_label"},
                    "name": label,
                }
    choices["operating_system.version"]["includeBuild"] = policy.field_enabled("operating_system", "build")
    return {key: {**c, "enabled": eligible(c, policy)} for key, c in choices.items()}


def entries_with(docs, section, identity, index=None):
    """The section's entries carrying `identity`, in recorded order, looked up in `index`: the
    section's entries grouped once by those identity fields. A point read samples every choice, and
    a scan of the section per choice was 3N x N comparisons for N applications, run on the event loop
    every request shares. One `index` serves one document set. Without one, or for an identity value
    a dict cannot key (a list or an object), the section is scanned: the cheaper way to sample once."""
    keys = tuple(sorted(identity))
    probe = tuple(identity[k] for k in keys)
    try:
        hash(probe)
    except TypeError:
        index = None
    if index is None:
        return [body for body in docs[section] if all(body.get(k) == v for k, v in identity.items())]
    if (section, keys) not in index:
        grouped = index[section, keys] = {}
        for body in docs[section]:
            with suppress(TypeError):  # A JSON list or object equals only its own kind, never a hashable probe.
                grouped.setdefault(tuple(body.get(k) for k in keys), []).append(body)
    return index[section, keys].get(probe, [])


def value_for(choice, docs, aperture, assessment, connection_id, *, group_memberships_complete=None, index=None):
    """One choice's value in `docs`. To sample many choices from the same `docs`, pass each the same
    `index` dict, so finding an entry is a lookup rather than a scan of its section."""
    if not choice["enabled"]:
        return {"state": "disabled", "value": None}
    section, key = choice["section"], choice["key"]
    if key == "observation.lastCheckIn":
        value = assessment.get("lastCheckIn") if assessment else None
        return {"state": "present" if value else "not_recorded", "value": value}
    if section not in docs:
        return {"state": "not_observed" if section in aperture else "outside_aperture", "value": None}
    if key.startswith("findings."):
        value = assessment.get(choice["field"]) if assessment else None
        return {"state": "present" if value is not None else "not_recorded", "value": value}
    if key == "applications.count":
        return {"state": "present", "value": len(docs[section])}
    if choice.get("kind"):
        if choice.get("connectionId") not in (None, connection_id):
            return {"state": "not_observed", "value": None}
        identity = choice["identity"]
        group = choice["kind"] == "group_membership"
        if group:
            if not has_group_id(identity):  # A saved slot from a malformed legacy entry.
                return {"state": "not_observed", "value": None}
            identity = {"groupId": str(identity["groupId"])}
        matches = entries_with(docs, section, identity, index)
        if not matches:
            return {"state": "not_observed" if group and not group_memberships_complete else "empty", "value": None}
        values = [path_value(body, choice["field"]) for body in matches]
        value = values[0] if len(values) == 1 else values
        if choice.get("kind") == "extension_attribute" and isinstance(value, list):
            value = value[0] if value else ""
    else:
        value = path_value(docs[section], choice["field"])
        if key == "operating_system.version" and choice.get("includeBuild") and value is not None:
            build = docs[section].get("build")
            value = f"{value} ({build})" if build else value
    return {"state": "not_observed" if value is None else "empty" if value == [] or value == "" else "present", "value": value}


def bounded(choices, limit=CHOICES):
    """At most `limit` choices, in their own order: every scalar field, then the first entries of each
    section, a smaller section whole and the larger ones sharing what is left. A Mac with thousands of
    applications still lists its extension attributes and groups before anyone searches."""
    sizes: dict[str, int] = {}
    for choice in choices:
        if choice.get("kind"):
            sizes[choice["section"]] = sizes.get(choice["section"], 0) + 1
    room, share = limit - (len(choices) - sum(sizes.values())), {}
    for served, (section, size) in enumerate(sorted(sizes.items(), key=lambda item: item[1])):
        share[section] = min(size, max(room, 0) // (len(sizes) - served))
        room -= share[section]
    kept = []
    for choice in choices:
        if choice.get("kind"):
            if not share[choice["section"]]:
                continue
            share[choice["section"]] -= 1
        kept.append(choice)
    return kept


def found(choice, needle):
    """Whether `needle` (lower case) is in what Customize shows of a sampled choice: its label, its
    entry's identity, and its value as the list prints it."""
    value = choice["sample"]["value"]
    if value is None:
        value = ""
    elif isinstance(value, list):
        value = ", ".join(map(str, value))
    elif not isinstance(value, str):
        value = json.dumps(value, default=str)
    identity = (choice.get("identity") or {}).values()
    return needle in " ".join([choice["label"], *map(str, identity), value]).lower()


@router.get("/{device_id}/history")
async def history(device_id: int, page: int = Query(1, ge=1), db=Depends(get_db)):
    device = await device_for(db, device_id)
    query = points_query(device)
    rows = (
        (
            await db.execute(
                select(query)
                .order_by(query.c.observed_at.desc(), query.c.collected_at.desc(), query.c.key.desc())
                .offset((page - 1) * 12)
                .limit(13)
            )
        )
        .mappings()
        .all()
    )
    return {
        "items": [
            {"id": r["key"], "observedAt": r["observed_at"], "collectedAt": r["collected_at"], "kind": r["kind"]}
            for r in rows[:12]
        ],
        "hasMore": len(rows) > 12,
        "page": page,
    }


class SlotLayout(NamedTuple):
    choices: dict[str, dict]
    slots: list[dict]
    aliases: dict[str, str]


def slot_layout(options, saved, policy):
    # Old preferences hashed the raw JSON ID. Keep the first saved key and its position even
    # if a layout contains both representations. Requests from an older open page can use either.
    by_identity, aliases = {}, {}
    for slot in saved:
        key = slot["key"]
        if slot.get("kind") == "group_membership" and has_group_id(slot["identity"]):
            identity = {"groupId": str(slot["identity"]["groupId"])}
            key = entry_key(slot["connectionId"], slot["kind"], identity, slot["field"])
        first = by_identity.setdefault(key, slot)
        aliases[key] = aliases[slot["key"]] = first["key"]
    for key, slot in by_identity.items():
        if key != slot["key"] and key in options:
            options[slot["key"]] = {**options.pop(key), "key": slot["key"]}
    slots = [{**options.get(s["key"], s), "enabled": eligible(s, policy)} for s in by_identity.values()]
    return SlotLayout(options, slots, aliases)


async def context(db, device, key, principal):
    row, span, point = await point_for(db, device, key)
    policy = await load_policy(db)
    docs = await documents(db, span)
    current = await db.scalar(
        select(Span).where(
            Span.mdm_connection_id == device.mdm_connection_id,
            Span.subject_kind == "computer",
            Span.subject_id == device.external_id,
            Span.is_current,
        )
    )
    current_docs = docs if current and current.id == span.id else await documents(db, current)
    # A choice per entry and field: about half a second for a Mac at the ingest ceiling of 32,767
    # applications. Built off the event loop, so every other request keeps being served meanwhile.
    options = await asyncio.to_thread(choices_for, docs, policy, device.mdm_connection_id)
    if current_docs is not docs:  # The latest point is the current span: its choices are already here.
        options |= await asyncio.to_thread(choices_for, current_docs, policy, device.mdm_connection_id)
    pref = await db.get(Preference, (principal.tenant_id, principal.account.id))
    slots = pref.slots if pref else [options[key] for key in DEFAULTS]
    return row, span, point, docs, slot_layout(options, slots, policy)


async def summary_for(db, recorded: Point | None):
    """Keep finished attribution after queue pruning. A wait belongs to one source receipt."""
    status = recorded.summary_status if recorded else "unavailable"
    reason = recorded.summary_reason if recorded else None
    provider = recorded.summary_provider if recorded else None
    deadline = cause = None
    if status in ("unavailable", "pending", "processing"):
        settings = await db.scalar(select(InventorySummarySettings))
        if not settings or not settings.enabled or not await ai_features_enabled(db):
            status, reason = "disabled", None
        elif status == "unavailable" and recorded and recorded.source_id is not None:
            # Intake commits its receipt marker and the comparison together. Re-read both in
            # one snapshot in case a worker collected it while this page loaded.
            receipt = (
                await db.execute(
                    select(awaiting_intake(settings), Point)
                    .select_from(EventOutbox)
                    .outerjoin(Point, Point.source_id == EventOutbox.id)
                    .where(EventOutbox.id == recorded.source_id)
                    .execution_options(populate_existing=True)
                )
            ).one_or_none()
            if receipt and receipt[0]:
                status, reason = "pending", "awaiting_comparison"
            elif receipt and receipt[1]:
                recorded = receipt[1]
                status, reason, provider = recorded.summary_status, recorded.summary_reason, recorded.summary_provider
    expired = reason in ("expired", EXPIRED_WAITING, EXPIRED_PAUSED)
    if recorded and recorded.source_id is not None and (status in ("pending", "processing") or expired):
        # The queue can move from waiting to processing between history writes.
        job = (
            await db.execute(
                select(
                    Job.tenant_id,
                    Job.status,
                    Job.reason,
                    Job.created_at,
                    Job.expires_at,
                    Job.automatic,
                    Job.attempts,
                    Job.correlation,
                ).where(Job.source_id == recorded.source_id)
            )
        ).one_or_none()
        if expired:
            if job:
                deadline = job.expires_at
            elif reason in (EXPIRED_WAITING, EXPIRED_PAUSED) and recorded.collected_at is not None:
                # Both live capture and import preserve event.created_at here.
                # This reason identifies the one-hour source deadline, even
                # after queue pruning. Older generic expiries stay unknown.
                deadline = recorded.collected_at + timedelta(hours=1)
        elif job and job.status in ("pending", "processing"):
            # A retry keeps the last attempt's reason on its row while it runs. That is not
            # what is happening now, so only a waiting job says why it waits.
            status, reason, deadline = job.status, job.reason if job.status == "pending" else None, job.expires_at
            # Only the head of the queue has its wait recorded. Everything behind it waits for the same service.
            if job.automatic and job.status == "pending" and reason in (None, dispatch.PAUSED):
                clock = datetime.now(UTC)
                if fault := await dispatch.paused_service(db, job, clock):
                    reason, provider, cause = dispatch.PAUSED, fault.provider, fault.reason
                elif reason or dispatch.queue_waited(job, clock):
                    reason = dispatch.WAITING
                else:
                    reason = "queued_for_service"
    return {
        "status": status,
        "text": recorded.summary if recorded else None,
        "provider": provider,
        "model": recorded.summary_model if recorded and status in ("completed", "cached") else None,
        "reason": reason,
        "cause": cause,
        "expiresAt": deadline,
    }


@router.get("/{device_id}/history/point")
async def detail(
    device_id: int,
    point: str = Query(max_length=40),
    q: str | None = Query(default=None, max_length=255),
    db=Depends(get_db),
    principal: Principal = Depends(current_principal),
):
    """A recorded state: the saved values with the state before them, and the choices Customize
    offers. `choices` lists at most 1,000 of them, sampled; with `q`, only those whose label,
    identity or value contains it, ignoring case. `choicesTotal` counts every choice that matches."""
    device = await device_for(db, device_id)
    row, span, recorded, docs, layout = await context(db, device, point, principal)
    query = points_query(device)
    # Same total ordering as the timeline, including equal inventory timestamps.
    prior_key = await db.scalar(
        select(query.c.key)
        .where(
            tuple_(query.c.observed_at, query.c.collected_at, query.c.key)
            < tuple_(row["observed_at"], row["collected_at"], point)
        )
        .order_by(query.c.observed_at.desc(), query.c.collected_at.desc(), query.c.key.desc())
        .limit(1)
    )
    previous_docs, previous_assessment, previous_aperture = {}, None, []
    if prior_key:
        _, previous_span, previous = await point_for(db, device, prior_key)
        previous_docs = await documents(db, previous_span)
        previous_assessment = previous.assessment if previous else None
        previous_aperture = await aperture_sections(db, previous_span.aperture_digest)
    aperture = await aperture_sections(db, span.aperture_digest)
    index, previous_index = {}, {}  # One per document set: every sample is a lookup.
    # Read on the event loop: `offered` samples in a worker thread, which must not touch the session.
    assessment = recorded.assessment if recorded else None
    connection_id, complete = device.mdm_connection_id, span.group_memberships_complete

    def selected_value(choice):
        return value_for(choice, docs, aperture, assessment, connection_id, group_memberships_complete=complete, index=index)

    values = []
    for choice in layout.slots:
        values.append(
            {
                **choice,
                **selected_value(choice),
                "before": value_for(
                    choice,
                    previous_docs,
                    previous_aperture,
                    previous_assessment,
                    device.mdm_connection_id,
                    group_memberships_complete=previous_span.group_memberships_complete,
                    index=previous_index,
                )
                if prior_key
                else None,
            }
        )
    # The ledger sections this observation moved, against the span before it in the ledger's
    # own chain (#644): what the card can name when the AI comparison had nothing in its scope
    # to say. Empty for a first span, and for a state the ledger did not open a span for.
    recorded_sections: list[str] = []
    if span.previous_id:
        before_span = await db.get(Span, span.previous_id)
        previous_digests = (before_span.section_digests or {}) if before_span else {}
        recorded_sections = [name for name, value in (span.section_digests or {}).items() if previous_digests.get(name) != value]

    def offered():
        """The choices Customize lists, sampled, and how many match. A search samples every choice
        to read its value, so it runs off the event loop with the choices themselves."""
        choices = list(layout.choices.values())
        if not q:
            return [{**choice, "sample": selected_value(choice)} for choice in bounded(choices)], len(choices)
        needle = q.lower()
        matches = [choice for choice in ({**c, "sample": selected_value(c)} for c in choices) if found(choice, needle)]
        return bounded(matches), len(matches)

    shipped, total = await asyncio.to_thread(offered)
    return {
        "id": point,
        "kind": row["kind"],
        "spanId": str(span.id),
        "observedAt": row["observed_at"],
        "collectedAt": row["collected_at"],
        "values": values,
        "choices": shipped,
        "choicesTotal": total,
        "baseline": prior_key is None,
        "recordedSections": recorded_sections,
        "assessment": recorded.assessment if recorded else None,
        "summary": await summary_for(db, recorded),
    }


@router.put("/{device_id}/history/preferences")
async def save_preferences(
    device_id: int, body: Selection, db=Depends(get_db), principal: Principal = Depends(current_principal)
):
    device = await device_for(db, device_id)
    if len(set(body.slots)) != len(body.slots):
        raise HTTPException(422, "Choose each value only once")
    if not body.point:
        raise HTTPException(422, "Select a recorded observation first")
    _, _, _, _, layout = await context(db, device, body.point, principal)
    keys = [layout.aliases.get(key, key) for key in body.slots]
    if len(set(keys)) != len(keys):
        raise HTTPException(422, "Choose each value only once")
    existing = {s["key"]: s for s in layout.slots}
    chosen = []
    for key in keys:
        choice = layout.choices.get(key)
        if choice and choice["enabled"]:
            chosen.append({k: v for k, v in choice.items() if k != "preview"})
        elif key in existing:  # A disabled or absent saved slot may remain while another slot is edited.
            chosen.append({k: v for k, v in existing[key].items() if k != "preview"})
        else:
            raise HTTPException(422, "This value is not available under the current Change Log policy")
    statement = insert(Preference).values(account_id=principal.account.id, slots=chosen)
    await db.execute(statement.on_conflict_do_update(index_elements=["tenant_id", "account_id"], set_={"slots": chosen}))
    await db.commit()
    return {"slots": [s["key"] for s in chosen]}


@router.get("/{device_id}/history/previous")
async def previous_value(
    device_id: int,
    point: str = Query(max_length=40),
    slot: str = Query(max_length=200),
    db=Depends(get_db),
    principal: Principal = Depends(current_principal),
):
    """The newest state before `point` recording a different value for `slot` than `point` does (#617), from recorded
    content and retained assessments only; at most SCAN earlier states, each section's content read once."""
    device = await device_for(db, device_id)
    row, span, recorded, docs, layout = await context(db, device, point, principal)
    slot = layout.aliases.get(slot, slot)
    choice = next((c for c in layout.slots if c["key"] == slot), None) or layout.choices.get(slot)
    if choice is None:
        raise HTTPException(404, "This value is not recorded for this device")
    section, apertures, entries = choice["section"], {}, {}
    contents = {span.section_digests.get(section): docs}  # The selected state's own, as the card read it.

    async def value_at(then, assessment):
        digest = then.section_digests.get(section)
        if digest not in contents:
            own = slot.startswith(("findings.", "observation."))  # A total or a clock is the point's, not the section's.
            contents[digest] = ({section: []} if digest else {}) if own else await documents(db, then, section, entries)
        if then.aperture_digest not in apertures:
            apertures[then.aperture_digest] = await aperture_sections(db, then.aperture_digest)
        value = value_for(
            choice,
            contents[digest],
            apertures[then.aperture_digest],
            assessment,
            device.mdm_connection_id,
            group_memberships_complete=then.group_memberships_complete,
        )
        return value, (value["state"], json.dumps(value["value"], sort_keys=True, default=str))

    selected = (await value_at(span, recorded.assessment if recorded else None))[1]  # State and JSON: 0, false, missing differ.
    query = points_query(device)
    order = query.c.observed_at, query.c.collected_at, query.c.key  # The timeline's one total order, newest first.
    earlier = select(query).where(tuple_(*order) < tuple_(row["observed_at"], row["collected_at"], point))
    rows = (await db.execute(earlier.order_by(*(c.desc() for c in order)).limit(SCAN + 1))).mappings().all()
    spans = {s.id: s for s in await db.scalars(select(Span).where(Span.id.in_({r["span_id"] for r in rows})))}
    fields = (choice["field"], "lastCheckIn")  # All value_for reads of an assessment; never its evidence body.
    ids = [uuid.UUID(r["key"][2:]) for r in rows if r["key"].startswith("p:")]
    found = await db.execute(select(Point.id, *(Point.assessment[f] for f in fields)).where(Point.id.in_(ids)))
    held = {f"p:{i}": dict(zip(fields, v, strict=True)) for i, *v in found}
    for searched, r in enumerate(rows[:SCAN], 1):
        value, compared = await value_at(spans[r["span_id"]], held.get(r["key"]))
        if compared != selected:  # Its page: the states before it in that order, twelve a page.
            newer = tuple_(*order) > tuple_(r["observed_at"], r["collected_at"], r["key"])
            page = await db.scalar(select(func.count()).select_from(query).where(newer)) // 12 + 1
            state = {"id": r["key"], "kind": r["kind"], "observedAt": r["observed_at"], "collectedAt": r["collected_at"]}
            return {"previous": {**state, **value, "page": page}, "searched": searched, "complete": True}
    return {"previous": None, "searched": min(len(rows), SCAN), "complete": len(rows) <= SCAN}

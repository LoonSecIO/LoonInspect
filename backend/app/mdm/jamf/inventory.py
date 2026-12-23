"""What a read of Jamf computers asks, and what each answer says beside the inventory itself (#1244).

app.mdm.service's device sweep and catalog refresh call these, and app.mdm.jamf.computer for one computer. They hold what
only Jamf Pro has: the collection settings an aperture records, the filter and API version of a recent-activity read,
which Macs a page returned and under which ids, a list section Jamf answered without, and the two catalogs behind a
record's department and building ids. The run, its failure accounting and the ledger stay with the callers.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.runs import log as run_log
from app.mdm.jamf import contract as jamf_contract
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.contract import V0_SECTIONS, Aperture, build_aperture
from app.mdm.org_units import BUILDING, DEPARTMENT, record_org_units
from app.models.schema import MdmConnection, Run


async def capture_aperture(
    client: JamfClient,
    http: httpx.AsyncClient,
    *,
    sections: Sequence[str] = V0_SECTIONS,
    quarantined_extension_attributes: Iterable[str] = (),
) -> Aperture:
    """Read how Jamf is configured to inventory, and stamp it with how we asked.

    Two reads per run (version, inventory-collection settings) — never per device.
    Either may be unavailable to an API client without the privilege; the aperture
    records the absence rather than failing the sweep. The sections and quarantine are
    the collection's, so a narrowed collection is an explicit aperture rather than
    every omitted section "disappearing".
    """
    version = await client.fetch_version(http)
    settings = await client.fetch_inventory_collection_settings(http)
    return build_aperture(
        host=client.host,
        jamf_version=version,
        sections=sections,
        inventory_collection=settings,
        quarantined_extension_attributes=quarantined_extension_attributes,
    )


def inventory_question(run: Run | None, aperture: Aperture, selector: str | None) -> tuple[str | None, int]:
    """The filter a sweep sends Jamf and the inventory API version it asks: the collection's selector and v4, unless
    the run is a recent-activity one, whose window needs the fields this Jamf Pro's version has. That run keeps the
    filter it was sent with in its coverage."""
    if run is None or (run.coverage_scope or {}).get("kind") != "recent_activity":
        return selector, 4
    from app.mdm.recent_activity import activity_selector, inventory_api_version

    version = aperture.document["collector"].get("version")
    inventory_version = inventory_api_version(version)
    selector = activity_selector(run.coverage_scope, version)
    run.coverage_scope = {**run.coverage_scope, "effectiveSelector": selector}
    return selector, inventory_version


async def _log_aperture(db: AsyncSession, run: Run, aperture_digest: str, sections: Sequence[str], selector: str | None) -> None:
    """What this sweep reads, on the run's own log, and what it cannot tell without Jamf's General section."""
    await run_log(
        db,
        run,
        "info",
        "aperture captured",
        apertureDigest=aperture_digest[:12],
        sections=list(sections),
        selector=selector,
    )
    if "general" not in sections:
        # A page carries only the sections it asked for, and Jamf keeps a Mac's report
        # time in General — so say why this run's unchanged Macs read `repeat`
        # (`ledger.observed_clock`).
        await run_log(
            db,
            run,
            "info",
            "This sweep does not read the general (GENERAL) section, where Jamf keeps each Mac's last "
            "inventory report time. A Mac whose sections read the same counts as a repeat, and its last "
            "report time on record stands until a sweep that reads general.",
        )


class ReturnedComputers:
    """Which Macs Jamf returned to one sweep, noted before each is recorded: the census's evidence (#183)."""

    def __init__(self, sections: Sequence[str]) -> None:
        self.sections = sections
        self.ids: list[str] = []
        # The census's second key (#475): (serial, UDID) -> the id this sweep carried them under — both,
        # because a serial under a new UDID is a board swap, not a return. None rather than {} without
        # `hardware`: "a fleet with no serials" and "none were asked for" are different facts.
        self.lineage: dict[tuple[str, str], str] | None = {} if "hardware" in sections else None
        self.unanswered: dict[str, tuple[int, str]] = {}  # section -> computers answered without it, first Jamf ID (#1265)

    def note(self, raw: Mapping) -> tuple[object, object]:
        """Count this record in; return its Jamf ID and serial number, as Jamf wrote them, for the run's own lines."""
        jamf_id = raw.get("id")
        serial = (raw.get("hardware") or {}).get("serialNumber")
        if jamf_id is not None:
            self.ids.append(str(jamf_id))
            if serial and raw.get("udid") and self.lineage is not None:
                self.lineage[(str(serial), str(raw["udid"]))] = str(jamf_id)
        note_unanswered(self.unanswered, raw, self.sections)
        return jamf_id, serial


async def _refresh_org_units(
    db: AsyncSession, connection: MdmConnection, client: JamfClient, http: httpx.AsyncClient
) -> dict[str, int | None]:
    """Cache Jamf's department and building names for this connection.

    Two paged reads of tens of rows each — the whole cost of turning `departmentId: "7"`
    into "Engineering" for every device in the fleet (app.mdm.org_units). Not an
    observation and not hashed: renaming a department changes nothing about any Mac.
    """
    counts: dict[str, int | None] = {}
    for kind, units in (
        (DEPARTMENT, await client.fetch_departments(http)),
        (BUILDING, await client.fetch_buildings(http)),
    ):
        counts[kind] = await record_org_units(db, connection_id=connection.id, kind=kind, units=units)
    return counts


async def _log_org_units(db: AsyncSession, run: Run, org_units: dict[str, int | None]) -> None:
    """The run's own record of the two catalogs: how many names were cached, and — when the API
    client may not read one — that its names were cleared and which privilege brings them back
    (#450). The line an operator reads on the run, not only in the container log."""
    await run_log(
        db,
        run,
        "info",
        "department and building names cached",
        departments=org_units[DEPARTMENT] or 0,
        buildings=org_units[BUILDING] or 0,
    )
    for kind, privilege in ((DEPARTMENT, "Read Departments"), (BUILDING, "Read Buildings")):
        if org_units[kind] is None:
            await run_log(
                db,
                run,
                "warning",
                f"{kind} names cleared: this Jamf API client cannot read {kind}s; grant its API role {privilege}",
            )


def note_unanswered(tally: dict[str, tuple[int, str]], raw: Mapping, sections: Sequence[str]) -> dict[str, tuple[int, str]]:
    """Count this computer under each list section Jamf answered it without (#1265), keeping the first one's Jamf ID:
    two values a section, however large the fleet. Returns `tally`."""
    for name in jamf_contract.unanswered_sections(raw, sections):
        count, first = tally.get(name, (0, str(raw.get("id"))))
        tally[name] = (count + 1, first)
    return tally


async def log_unanswered(db: AsyncSession, run: Run, tally: Mapping[str, tuple[int, str]]) -> None:
    """One warning per section Jamf answered without its list this run, never one per Mac (#1265): how many
    computers, and the first one's Jamf ID to look up. What it says LoonInspect did is the contract's rule
    (`unanswered_sections`): each keeps its earlier list, and nothing is recorded or sent as removed."""
    for name, (count, first) in tally.items():
        computers = f"{count} computer{'' if count == 1 else 's'}"
        await run_log(
            db,
            run,
            "warning",
            f"Jamf answered {computers} without the {name} ({jamf_contract.SECTIONS[name].jamf_section}) section this run "
            f"asked for; the first was Jamf ID {first}. LoonInspect kept each one's earlier list and recorded nothing as "
            "removed. Next: open that computer's inventory in Jamf Pro and look for the section (troubleshooting.md §1 step 9).",
            section=name,
            computers=count,
            jamfId=first,
        )

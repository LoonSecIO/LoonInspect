"""What a read of Jamf computers asks, and what each answer says beside the inventory itself (#1244).

app.mdm.service's device sweep and catalog refresh call these, and app.mdm.jamf.computer for one computer. They hold what
only Jamf Pro has: the collection settings an aperture records, the filter and API version of a recent-activity read,
which Macs a page returned and under which ids, the Macs on record that no page named, a list section Jamf answered
without, and the two catalogs behind a record's department and building ids. The run, its failure accounting and the
ledger stay with the callers.
"""

from __future__ import annotations

import random
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.runs import beat
from app.core.runs import log as run_log
from app.mdm.jamf import contract as jamf_contract
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.contract import V0_SECTIONS, Aperture, build_aperture
from app.mdm.jamf.errors import JamfSignInError, computer_read_error
from app.mdm.org_units import BUILDING, DEPARTMENT, record_org_units
from app.models.schema import MdmConnection, Run
from app.observations.contract import SUBJECT_COMPUTER
from app.observations.departure import absent_from

# The most Macs one sweep asks Jamf for by ID because its pages did not name them (#1345), so a mass deletion does not
# become a read per computer deleted. The smart groups of a large tenant already cost a sweep hundreds of reads. The rest
# count as present and the next sweep goes on with them, so a larger deletion departs over several sweeps.
UNLISTED_ASKED_AT_MOST = 500
# Reads in a row without a usable answer, each already retried by the client, that end the asking: Jamf is not answering.
UNLISTED_FAILURES_IN_A_ROW = 3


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


@dataclass
class UnlistedComputers:
    """The Macs on record that a sweep's pages did not name, and what Jamf said when asked for each by its ID (#1345)."""

    total: int = 0
    asked: int = 0
    gone: set[str] = field(default_factory=set)  # Jamf's 404: the only ones the census may depart
    failed: int = 0
    first_failure: tuple[str, str] = ("", "")  # Jamf ID, and why its read was no use
    gave_up: bool = False


@dataclass
class Unanswered:
    """What Jamf's answers left out over one run (#1265, #1320): a few values, whatever the fleet's size."""

    # section -> the computers answered without it, and the first one's Jamf ID
    sections: dict[str, tuple[int, str]] = field(default_factory=dict)
    # an extension attribute list, by its place in Jamf's answer -> the computers answered without it
    lists: dict[str, int] = field(default_factory=dict)


class ReturnedComputers:
    """Which Macs Jamf returned to one sweep, noted before each is recorded: the census's evidence (#183)."""

    def __init__(self, sections: Sequence[str]) -> None:
        self.sections = sections
        self.ids: list[str] = []
        # The census's second key (#475): (serial, UDID) -> the id this sweep carried them under — both,
        # because a serial under a new UDID is a board swap, not a return. None rather than {} without
        # `hardware`: "a fleet with no serials" and "none were asked for" are different facts.
        self.lineage: dict[tuple[str, str], str] | None = {} if "hardware" in sections else None
        self.unanswered = Unanswered()
        self.unlisted = UnlistedComputers()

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

    async def every_computer(
        self,
        db: AsyncSession,
        connection: MdmConnection,
        client: JamfClient,
        http: httpx.AsyncClient,
        *,
        selector: str | None,
        page_size: int,
        inventory_version: int,
        run: Run | None,
    ) -> AsyncIterator[dict]:
        """Each computer Jamf's pages name, then each one on record that they did not name and Jamf still has (#1345).

        The pages are read by position. A computer deleted from a page already read moves every later row up by one, and
        one that is still there lands on no page; a Mac a webhook records after the last page is on none either. So a
        missing row is a question, asked by ID, and only Jamf's 404 answers that the computer is gone. The caller notes
        each record before it asks for the next. A sweep with a selector takes no census and asks for nobody."""
        async for raw in client.iter_computers(
            http, self.sections, rsql_filter=selector, page_size=page_size, inventory_version=inventory_version
        ):
            yield raw
        if selector is not None:
            return
        missing = await absent_from(db, connection_id=connection.id, subject_kind=SUBJECT_COMPUTER, listed=self.ids)
        await db.commit()  # the reads below can take minutes, and no transaction waits on Jamf
        unlisted, failures = self.unlisted, 0
        unlisted.total = len(missing)
        # A new order each sweep. In a fixed one, a few computers Jamf always fails on would end every sweep's asking at
        # the same place, and a deleted Mac behind them would stay listed for good.
        for jamf_id in random.sample(missing, min(len(missing), UNLISTED_ASKED_AT_MOST)):
            if run is not None:
                await beat(db, run)
            unlisted.asked += 1
            try:
                raw = await client.fetch_computer_detail(http, jamf_id)
            except JamfSignInError:
                raise
            except (httpx.HTTPError, ValueError) as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
                    unlisted.gone.add(jamf_id)
                    failures = 0
                    continue
                unlisted.failed += 1
                if unlisted.failed == 1:
                    unlisted.first_failure = (jamf_id, computer_read_error(exc) or str(exc))
                failures += 1
                if failures == UNLISTED_FAILURES_IN_A_ROW:
                    unlisted.gave_up = True
                    return
            else:
                failures = 0
                yield raw

    async def log_unlisted(self, db: AsyncSession, run: Run) -> None:
        """What became of the Macs on record that the pages did not name (#1345): the count, then what could not be
        checked and what was not asked, each with the next check. Nothing when the pages named every one."""
        unlisted = self.unlisted
        if not unlisted.total:
            return
        not_asked = unlisted.total - unlisted.asked
        present = unlisted.asked - len(unlisted.gone) - unlisted.failed
        await run_log(
            db,
            run,
            "info",
            f"Jamf's inventory pages did not name {_macs(unlisted.total)} on record, so this sweep asked Jamf for "
            f"{unlisted.asked} by Jamf ID: {len(unlisted.gone)} no longer in Jamf, {present} still there and read that way",
            unlisted=unlisted.total,
            asked=unlisted.asked,
            gone=len(unlisted.gone),
            present=present,
            failed=unlisted.failed,
            notAsked=not_asked,
        )
        if unlisted.failed:
            jamf_id, why = unlisted.first_failure
            await run_log(
                db,
                run,
                "warning",
                f"Could not be checked: {_macs(unlisted.failed)} that Jamf's inventory pages did not name. Counted as "
                "present, not departed. The next device sweep with an empty Selector asks again. The first was Jamf ID "
                f"{jamf_id}: {why}",
                jamfId=jamf_id,
            )
        if not_asked:
            why = (
                f"it stopped after {UNLISTED_FAILURES_IN_A_ROW} reads in a row had no usable answer"
                if unlisted.gave_up
                else f"a sweep asks for at most {UNLISTED_ASKED_AT_MOST}"
            )
            await run_log(
                db,
                run,
                "warning",
                f"Not asked for: {_macs(not_asked)} that Jamf's inventory pages did not name, because {why}. Counted as "
                "present, not departed. The next device sweep with an empty Selector goes on; run that collection again to "
                "go on now (troubleshooting.md §16 step 1).",
                notAsked=not_asked,
            )


def _macs(count: int) -> str:
    return f"{count} Mac{'' if count == 1 else 's'}"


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


def note_unanswered(tally: Unanswered | None, raw: Mapping, sections: Sequence[str]) -> Unanswered:
    """Count this computer under each list section Jamf answered it without (#1265), keeping the first one's Jamf ID:
    two values a section, however large the fleet. Under extension_attributes, also under each of that section's lists
    its answer left out (#1320): one more value a list. Returns `tally`, or a new one for a read of one computer."""
    tally = Unanswered() if tally is None else tally
    for name in jamf_contract.unanswered_sections(raw, sections):
        count, first = tally.sections.get(name, (0, str(raw.get("id"))))
        tally.sections[name] = (count + 1, first)
    for path in jamf_contract.unanswered_extension_attribute_lists(raw, sections):
        tally.lists[path] = tally.lists.get(path, 0) + 1
    return tally


async def log_unanswered(db: AsyncSession, run: Run, tally: Unanswered) -> None:
    """One warning per section Jamf answered without its list this run, never one per Mac (#1265): how many
    computers, and the first one's Jamf ID to look up. What it says LoonInspect did is the contract's rule
    (`unanswered_sections`): each keeps its earlier list, and nothing is recorded or sent as removed.

    Extension attributes get the same one warning in their own words (#1320). Jamf answers them in several lists and one
    list short leaves all of that Mac's attributes unread, so the line names each list that was missing, by the section
    it sits under. Its `lists` field has each one's place in Jamf's answer and how many computers lacked it."""
    for name, (count, first) in tally.sections.items():
        computers = f"{count} computer{'' if count == 1 else 's'}"
        if name == "extension_attributes":
            await run_log(
                db,
                run,
                "warning",
                f"Jamf answered {computers} with an extension attribute list missing; the first was Jamf ID {first}. "
                f"Missing for one or more of them: {_lists(tally.lists)}. LoonInspect read none of their extension "
                "attributes, kept each one's earlier values and recorded nothing as removed. Next: look for that computer's "
                "extension attributes in Jamf Pro (troubleshooting.md §1 step 9).",
                section=name,
                computers=count,
                jamfId=first,
                lists={path: tally.lists[path] for path in _in_order(tally.lists)},
            )
            continue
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


def _in_order(paths: Iterable[str]) -> list[str]:
    """The top-level list first, then the others as the contract orders their sections: which Mac a sweep read first does
    not reorder the line."""
    order = [jamf_contract.EXTENSION_ATTRIBUTES_KEY, *(spec.response_key for spec in jamf_contract.SECTIONS.values())]
    return sorted(paths, key=lambda path: order.index(path.split(".")[0]))


def _lists(paths: Iterable[str]) -> str:
    """The lists by the section each sits under, named as a collection names its sections: "the top-level list and the
    lists under general, purchasing"."""
    section_of = {spec.response_key: name for name, spec in jamf_contract.SECTIONS.items()}
    ordered = _in_order(paths)
    under = [section_of[path.split(".")[0]] for path in ordered if "." in path]
    named = ["the top-level list"] if len(under) < len(ordered) else []
    if under:
        named.append(f"the list{'' if len(under) == 1 else 's'} under {', '.join(under)}")
    return " and ".join(named)

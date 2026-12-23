"""What an observation is, whoever read it (#1246): the kinds of thing the ledger keeps, and the shape a read of one
arrives in.

The ledger, the departures, the change log and the re-emit pass these around. What fills them, what an entry's keys are
called and how a digest is made belong to a provider's own contract. Jamf's is app.mdm.jamf.contract, which still
exports every name here, so nothing that imports them from there has to move. The modules that still ask that contract
for more than these are listed in tests/test_jamf_boundary.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

# Jamf's group membership scope is computers; definitions come from a different endpoint
# and are observed as their own subject kind.
SUBJECT_COMPUTER = "computer"
SUBJECT_COMPUTER_GROUP = "computer_group"
# The extension-attribute *definition* (#178): the object an admin creates once, as
# opposed to the value a device reports for it (the `extension_attributes` section). Its
# own subject for the same reason a group's definition is — it is deleted on the same
# cadence and for the same reasons, and a departure needs a census to be absent from.
# Adding a subject kind moves no existing digest (the kind is hashed into the recipe, so
# a new kind is only ever new digests), which is why it is not a contract-version event.
SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION = "extension_attribute_definition"


@dataclass(frozen=True)
class Entry:
    kind: str
    digest: str
    body: dict
    label: str | None = None


@dataclass(frozen=True)
class SectionContent:
    name: str
    digest: str
    body: dict | None = None  # scalar sections
    entries: tuple[Entry, ...] = ()  # list sections, sorted by digest, unique

    @property
    def is_list(self) -> bool:
        return self.body is None

    @property
    def entry_digests(self) -> list[str]:
        return [entry.digest for entry in self.entries]


@dataclass(frozen=True)
class Observation:
    subject_kind: str
    subject_id: str
    sections: dict[str, SectionContent]
    observed_at: datetime | None = None  # device time where the source has one
    udid: str | None = None
    serial_number: str | None = None
    management_id: str | None = None
    label: str | None = None  # a display name for the subject, never hashed
    warnings: tuple[str, ...] = field(default=())
    description: str | None = None  # EA display metadata, outside the hashed section
    flat_definition_input: bool = False  # collection provenance, outside the hashed section
    group_memberships_complete: bool | None = None  # response provenance, outside the v0 content digest

    @property
    def section_digests(self) -> dict[str, str]:
        return {name: content.digest for name, content in sorted(self.sections.items())}


@dataclass(frozen=True)
class Aperture:
    document: dict
    digest: str

"""The narrow contract between optional Jamf collectors and the observation ledger."""

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrackedObject:
    id: str
    name: str
    fields: dict
    source: str | None = field(default=None, repr=False)


@dataclass(slots=True)
class CollectionResult:
    kind: str
    state: str
    objects: list[TrackedObject] = field(default_factory=list)
    discovered: int | None = None
    reason: str | None = None

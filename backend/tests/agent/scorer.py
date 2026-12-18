"""Grade a reply against a question's expected answer, in plain code (#1169, #1162).

A term matches only as a whole word or a whole phrase, case and spacing aside: `fail` is not found
in "failures", `4` not in "syn-eng-04", "4.5", "4,000" or "4 000", and `6.0.2` not in "16.0.2",
"6.0.21" or "6.0.2.1". The spike's scorer matched substrings, and on q20 it passed a reply saying
the failed run succeeded "with no failures". A sentence's own full stop or comma after a term still
lets it match ("4, all in Finance"), and so does the bundle suffix after a name: "Firefox.app"
names Firefox.

Hostnames are graded as a set: the reply names every expected Mac and no other. Any name shaped
like the fleet's counts, so a Mac the reply invents, such as syn-ops-02, is an extra Mac.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HOSTNAME = re.compile(r"(?<![\w.-])syn-[a-z]+-\d+(?![\w-])", re.IGNORECASE)


@dataclass(frozen=True)
class Expected:
    hosts: frozenset[str] | None = None  # exactly these Macs; None when the answer names no Mac
    words: tuple[str, ...] = ()  # every one of these
    one_of: tuple[tuple[str, ...], ...] = ()  # at least one from each group
    never: tuple[str, ...] = ()  # none of these

    def as_dict(self) -> dict:
        return {
            "hosts": sorted(self.hosts) if self.hosts is not None else None,
            "words": list(self.words),
            "one_of": [list(group) for group in self.one_of],
            "never": list(self.never),
        }


@dataclass
class Verdict:
    correct: bool
    problems: list[str] = field(default_factory=list)
    precision: float | None = None
    recall: float | None = None


def _plain(text: str) -> str:
    return " ".join(text.replace("\u2019", "'").replace("\u2018", "'").split()).lower()


def has(reply: str, term: str) -> bool:
    """Whether `term` is in `reply` as a whole word or phrase. A number or version is whole only
    with no digit joined to it by a dot either side; a name may be followed by one, as in "Firefox.app".
    A count is whole only outside a grouped number, "4,000" or "4 000": no digit joined to it by a comma
    either side, and no three-digit group joined to it by a space either side."""
    words = _plain(term).split()
    first, last = words[0], words[-1]
    before, after = r"(?<![\w-])", r"(?![\w-])"
    if first[0].isdigit():
        before += r"(?<!\d\.)"
    if first.isdigit():
        before += r"(?<!\d,)(?<!\d )" if len(first) == 3 else r"(?<!\d,)"
    if last[-1].isdigit():
        after += r"(?!\.\d)"
    if last.isdigit():
        after += r"(?!,\d)(?! \d{3}(?![\w-])(?!\.\d))"
    phrase = r"\s+".join(re.escape(word) for word in words)
    return re.search(before + phrase + after, _plain(reply)) is not None


def score(reply: str, expected: Expected) -> Verdict:
    verdict = Verdict(correct=True)
    if expected.hosts is not None:
        named = {host.lower() for host in HOSTNAME.findall(reply)}
        wanted = {host.lower() for host in expected.hosts}
        hit = named & wanted
        verdict.precision = len(hit) / len(named) if named else float(not wanted)
        verdict.recall = len(hit) / len(wanted) if wanted else 1.0
        if named != wanted:
            verdict.problems.append(f"Macs missing {sorted(wanted - named)}, extra {sorted(named - wanted)}")
    verdict.problems += [f"{term!r} absent" for term in expected.words if not has(reply, term)]
    verdict.problems += [f"none of {list(group)} present" for group in expected.one_of if not any(has(reply, t) for t in group)]
    verdict.problems += [f"{term!r} present" for term in expected.never if has(reply, term)]
    verdict.correct = not verdict.problems
    return verdict

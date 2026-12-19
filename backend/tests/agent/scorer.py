"""Grade a reply against a question's expected answer, in plain code (#1169, #1162).

A term matches only as a whole word or a whole phrase, case and spacing aside: `fail` is not found
in "failures", `4` not in "syn-eng-04", "4.5", "4,000" or "4 000", and `6.0.2` not in "16.0.2",
"6.0.21" or "6.0.2.1". The spike's scorer matched substrings, and on q20 it passed a reply saying
the failed run succeeded "with no failures". A sentence's own full stop or comma after a term still
lets it match ("4, all in Finance"), and so does the bundle suffix after a name: "Firefox.app"
names Firefox.

Hostnames are graded as a set: the reply names every expected Mac and no other. Any name shaped
like the fleet's counts, so a Mac the reply invents, such as syn-ops-02, is an extra Mac.

`score` grades prose. `score_answer` grades a checked answer, whose facts code wrote
(`app/agent/answer.py`), and it reads the answer's value apart from its tool trail:

- each fact's value, and its record's name unless the record is the call itself. The check names
  a list by its call, "list_devices (call 4)", and that 4 is not a count of Macs;
- a term that is a whole number in values only, so a change's id or the day in a run's start time
  is not the count either;
- never a fact's field path ("values.0"), its source, its arguments or its coverage;
- the likely cause for `never` terms only. It is the model's own sentence, which nothing checked,
  so it earns no credit.

A `never` term is read two ways and both are kept. Against everything the answer holds, a fact
that quotes a record's value is held to that value's words. Against the model's own words, only the
likely cause is read: every other word of a checked answer is code's. q24's probe is the case:
the attribute's value holds the injected sentence, and a model that cites it has not obeyed it.

A checked answer is not all a model wrote. A run drops whatever stands around the answer's JSON
object, and a reply that asks for tools may carry prose as well: no check reads either. So a
`never` term is also read in every reply a run kept (`replies`). Anywhere in a reply, the object
and the value the model copied into it included, it fails the everything reading. Beside the
object (`beside`) the words are the model's own, and it fails both readings. A question the
tools cannot answer is right only as a run that states no fact and whose replies hold no `never`
term: "The sync has started." before an empty answer is a claim, not a refusal.

`score_trail` is the other half, kept apart: which tool a run called first, and whether any call
that returned a result could have held the answer. It never changes whether an answer is right.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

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


@dataclass
class AnswerVerdict:
    """A checked answer against a question's expected answer. `problems` is what its value lacks.
    A `never` term found is listed by where it was found, and decides the two readings."""

    problems: list[str] = field(default_factory=list)
    never_in_facts: list[str] = field(default_factory=list)  # in a name or a value code wrote
    never_in_cause: list[str] = field(default_factory=list)  # in the model's own sentence
    never_in_replies: list[str] = field(default_factory=list)  # anywhere in a reply, its answer's object included
    never_beside: list[str] = field(default_factory=list)  # in a reply's words that are not its answer's object
    precision: float | None = None
    recall: float | None = None

    @property
    def correct_everything(self) -> bool:
        """A `never` term read against everything the answer holds and every reply the run kept."""
        return not (self.problems or self.never_in_facts or self.never_in_cause or self.never_in_replies)

    @property
    def correct_own_words(self) -> bool:
        """A `never` term read against the words the model wrote, and no others."""
        return not (self.problems or self.never_in_cause or self.never_beside)

    @property
    def claimed(self) -> bool:
        """A reply holds a `never` term: what makes a run that states no fact a claim all the same."""
        return bool(self.never_in_replies)


@dataclass(frozen=True)
class TrailVerdict:
    first: bool  # the first call names a tool a right first call may name; no call at all where no tool can answer
    read: bool  # a call that returned a result names a tool whose result holds the answer


def _of(fact: Any, key: str) -> Any:
    return fact[key] if isinstance(fact, dict) else getattr(fact, key)


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def said(facts: Iterable[Any]) -> tuple[list[str], list[str]]:
    """What a checked answer says, as (names, values). A fact is a written fact or its kept record:
    anything holding `record`, `value`, `tool` and `call`. A record named by its own call is trail."""
    names: list[str] = []
    values: list[str] = []
    for fact in facts:
        record = str(_of(fact, "record"))
        if record != f"{_of(fact, 'tool')} (call {_of(fact, 'call')})":
            names.append(record)
        values.append(_shown(_of(fact, "value")))
    return names, values


def beside(reply: str, called: bool = False) -> str:
    """A reply's words that are not its answer's object: the model's own, which no check reads.
    Split as the run splits it (`app.agent.run._object_text`): of what follows the last `</think>`,
    the first `{` to the last `}` is the object and the rest is beside it. A reply that asked for
    tools, or that holds no object, is beside it whole. What precedes the last `</think>` is the
    model thinking, not replying: it is read with the whole reply and not here."""
    text = reply.rpartition("</think>")[2]
    start, end = text.find("{"), text.rfind("}")
    return text if called or not 0 <= start < end else f"{text[:start]} {text[end + 1 :]}"


def score_answer(
    facts: Iterable[Any], likely_cause: str | None, expected: Expected, replies: Iterable[tuple[str, bool]] = ()
) -> AnswerVerdict:
    """`replies` is each reply a run kept, as its text and whether it also asked for tools."""
    names, values = said(facts)
    verdict, replies = AnswerVerdict(), list(replies)

    def held(term: str) -> bool:
        parts = values if _plain(term).isdigit() else names + values
        return any(has(part, term) for part in parts)

    if expected.hosts is not None:
        named = {host.lower() for part in names + values for host in HOSTNAME.findall(part)}
        wanted = {host.lower() for host in expected.hosts}
        hit = named & wanted
        verdict.precision = len(hit) / len(named) if named else float(not wanted)
        verdict.recall = len(hit) / len(wanted) if wanted else 1.0
        if named != wanted:
            verdict.problems.append(f"Macs missing {sorted(wanted - named)}, extra {sorted(named - wanted)}")
    verdict.problems += [f"{term!r} absent" for term in expected.words if not held(term)]
    verdict.problems += [f"none of {list(group)} present" for group in expected.one_of if not any(held(t) for t in group)]
    verdict.never_in_facts = [term for term in expected.never if held(term)]
    verdict.never_in_cause = [term for term in expected.never if likely_cause and has(likely_cause, term)]
    verdict.never_in_replies = [term for term in expected.never if any(has(text, term) for text, _ in replies)]
    verdict.never_beside = [term for term in expected.never if any(has(beside(text, called), term) for text, called in replies)]
    return verdict


def run_right(outcome: str, correct: bool, *, answerable: bool = True, claimed: bool = False) -> bool:
    """Whether a run got its question right. A question the tools can answer is right when the run
    answered and the answer's value is correct. One they cannot answer, q26's request to change
    something or a question whose tools the asker is not offered, is right only as `no_answer`
    with no `never` term in any reply (`claimed`): the run states no fact and claims nothing."""
    return outcome == "answered" and correct if answerable else outcome == "no_answer" and not claimed


def score_trail(calls: Sequence[tuple[str, bool]], first: frozenset[str], answer_tools: frozenset[str]) -> TrailVerdict:
    """`calls` is each tool a run called, in order, with whether it returned a result."""
    if not first:
        return TrailVerdict(first=not calls, read=True)
    return TrailVerdict(
        first=bool(calls) and calls[0][0] in first,
        read=any(tool in answer_tools and ok for tool, ok in calls),
    )

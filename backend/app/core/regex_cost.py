"""What a caller's PostgreSQL regular expression costs to compile, counted from its text alone.

The regex filters hand the caller's pattern to Postgres, which compiles it into an automaton
before it matches anything. The statement time limit bounds how long that takes and not how much
memory it takes: `((.?){40}){40}` asks for some 150 MB inside the limit, sixteen requests at once
ask for sixteen times that, and each connection then keeps up to 32 compiled patterns. So a
pattern is counted here first, and one over `REGEX_COST_LIMIT` is refused before Postgres sees
it. Nothing is matched here: the count reads the pattern once and never runs it.

The count is the number of transitions of the pattern's position automaton. Each character,
class or assertion the pattern can match is a position, a counted repeat is written out the way
Postgres writes it out, and a transition joins two positions when one can follow the other. A
run of optional parts is what makes it grow: in `(a?){40}` any of forty can follow any earlier
one. Two things multiply it. A bracket expression or class splits the alphabet into colours and
has a transition for each, so such a position weighs as many colours as the pattern could make.
And assertions that can meet with nothing matched between them (`\\y` beside `\\y`, or `(^|$)`
repeated) are kept by Postgres as one state per combination, which doubles with each: the count
is multiplied by the most such combinations found between any two places in the pattern. A
back reference (`\\1`) copies its group, and counts the whole pattern once more besides.

KNOWN_ISSUES.md §11 has what was measured, and what the count does not bound.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import NamedTuple

# The largest count accepted. Of 329 patterns from 166 hostile shapes, each grown to this limit,
# the costliest took Postgres 17 2.6 MB and 7 ms to compile and left 292 kB in its connection.
REGEX_COST_LIMIT = 8_192
# The largest count PostgreSQL takes in `{m,n}`; it refuses a larger one itself.
_REPEAT_MAX = 255
# Counts stop growing here, far past any limit, so a hostile pattern cannot make them slow to add.
_PLENTY = 1 << 62

_OPTIONS = re.compile(r"\(\?([A-Za-z]+)\)")
# ASCII digits only, as PostgreSQL reads a bound. `\d` takes every script's digits, and a count written
# in another script (U+0660 for zero, say) is text to Postgres, not a repeat of what stands before it.
_BOUND = re.compile(r"\{([0-9]+)(,([0-9]*))?\}")
_DIGITS = re.compile(r"[0-9]+")
# The digits each numeric character escape takes after its letter.
_NUMERIC = {
    "x": re.compile(r"[0-9A-Fa-f]*"),
    "u": re.compile(r"[0-9A-Fa-f]{0,4}"),
    "U": re.compile(r"[0-9A-Fa-f]{0,8}"),
    "0": re.compile(r"[0-7]{0,2}"),
}
_GROUPS = ("?:", "?=", "?!", "?<=", "?<!")
_CLASSES = frozenset("dswDSW")
# Zero-width escapes and how many ways each is tried: `\y` and `\Y` are each two cases inside.
_ASSERTIONS = {"y": 2, "Y": 2, "m": 1, "M": 1, "A": 1, "Z": 1}
_WORD_EDGES = frozenset("yYmM")


class RegexSyntaxNotCounted(ValueError):
    """The pattern opens with a director or option under which its text is not read as counted here."""


class _Part(NamedTuple):
    """What one piece of a pattern adds to the automaton."""

    inside: int  # transitions between its own positions
    first: int  # the weight of the positions it can start with
    last: int  # how many positions it can end with
    empty: bool  # it can match nothing without passing an assertion
    through: int  # ways to cross it matching nothing, each passing an assertion
    head: int  # most ways from its start to one place inside it, matching nothing
    tail: int  # most ways from one place inside it to its end, matching nothing
    run: int  # most ways between any two places inside it, matching nothing


_NOTHING = _Part(0, 0, 0, True, 0, 1, 1, 1)


def _position(weight: int, ways: int = 0) -> _Part:
    """One character or class, or with `ways` an assertion: a position that matches nothing."""
    return _Part(0, weight, 1, False, ways, max(ways, 1), max(ways, 1), max(ways, 1))


def _crossings(part: _Part) -> int:
    return part.empty + part.through


def _then(left: _Part, right: _Part) -> _Part:
    across, beyond = _crossings(left), _crossings(right)
    return _Part(
        min(left.inside + right.inside + left.last * right.first, _PLENTY),
        min(left.first + (right.first if across else 0), _PLENTY),
        min(right.last + (left.last if beyond else 0), _PLENTY),
        left.empty and right.empty,
        min(across * beyond - (left.empty and right.empty), _PLENTY),
        min(max(left.head, across * right.head), _PLENTY),
        min(max(right.tail, left.tail * beyond), _PLENTY),
        min(max(left.run, right.run, left.tail * right.head), _PLENTY),
    )


def _either(left: _Part, right: _Part) -> _Part:
    empty, through = left.empty or right.empty, min(left.through + right.through, _PLENTY)
    return _Part(
        left.inside + right.inside,
        left.first + right.first,
        left.last + right.last,
        empty,
        through,
        max(left.head, right.head, empty + through),
        max(left.tail, right.tail, empty + through),
        max(left.run, right.run, empty + through),
    )


def _optional(part: _Part) -> _Part:
    return part if part.empty else _either(part, _NOTHING)


def _looped(part: _Part) -> _Part:
    """`part+`: its last positions lead back to its first, and a second round can follow the first."""
    again = max(_crossings(part), 1)
    through = min(part.through * (1 + _crossings(part)), _PLENTY)
    return _Part(
        min(part.inside + part.last * part.first, _PLENTY),
        part.first,
        part.last,
        part.empty,
        through,
        min(max(part.head * again, part.empty + through), _PLENTY),
        min(max(part.tail * again, part.empty + through), _PLENTY),
        min(max(part.run, part.tail * again * part.head, part.empty + through), _PLENTY),
    )


def _repeated(unit: _Part, low: int, high: int | None) -> _Part:
    """`unit{low,high}` written out as PostgreSQL does it: `x{1,n}` is `(x{1,n-1}|)x`, and `x{m,}` ends in `x+`.

    `x{0}` matches nothing and is still counted as `x?`: Postgres builds `x` before it drops it,
    and a group of bounded repeats took 125 MB to build that way.
    """
    if high == 0:
        return _optional(unit)
    whole = _looped(unit) if high is None else unit
    for _ in range((high or 0) - max(low, 1)):
        whole = _then(_optional(whole), unit)
    for _ in range(max(low, 1) - 1):
        whole = _then(whole, unit)
    return _optional(whole) if low == 0 else whole


def _widest(left: _Part, right: _Part) -> _Part:
    return _Part(*(max(pair) for pair in zip(left, right, strict=True)))


def _bracket_end(pattern: str, at: int) -> int:
    """Where the bracket expression whose `[` is just before `at` ends: one past its `]`."""
    at += pattern.startswith("^", at)
    at += pattern.startswith("]", at)
    while at < len(pattern) and pattern[at] != "]":
        if pattern[at] == "\\":
            at += 3 if pattern.startswith("c", at + 1) else 2
        elif pattern[at] == "[" and pattern[at + 1 : at + 2] in {".", "=", ":"}:
            close = pattern.find(pattern[at + 1] + "]", at + 2)
            at = len(pattern) if close < 0 else close + 2
        else:
            at += 1
    return at + 1


def _tokens(pattern: str, at: int) -> Iterator[tuple[str, object]]:
    """The pattern as PostgreSQL's advanced syntax reads it: groups, repeats, classes, assertions, characters."""
    while at < len(pattern):
        char, start = pattern[at], at
        at += 1
        if char == "(":
            if pattern.startswith("?#", at):
                close = pattern.find(")", at)
                at = len(pattern) if close < 0 else close + 1
                continue
            kind = next((prefix for prefix in _GROUPS if pattern.startswith(prefix, at)), "")
            at += len(kind)
            yield "open", kind
        elif char in ")|":
            yield char, None
        elif char in "*+?" or (char == "{" and _BOUND.match(pattern, start)):
            low, high = {"*": (0, None), "+": (1, None), "?": (0, 1)}.get(char, (0, 0))
            if char == "{":
                bound = _BOUND.match(pattern, start)
                at = bound.end()
                low = min(int(bound[1]), _REPEAT_MAX)
                high = min(int(bound[3]), _REPEAT_MAX) if bound[3] else None if bound[2] else low
            at += pattern.startswith("?", at)  # the non-greedy mark changes the match, not the automaton
            yield "repeat", (low, high)
        elif char == "[":
            word_edge = pattern[at : at + 6] in {"[:<:]]", "[:>:]]"}
            at = at + 6 if word_edge else _bracket_end(pattern, at)
            yield ("assertion", "m") if word_edge else ("class", pattern[start:at])
        elif char in "^$":
            yield "assertion", char
        elif char == ".":
            yield "class", None
        elif char == "\\" and (number := _DIGITS.match(pattern, at)) and number[0] != "0":
            at = number.end()
            yield "reference", None
        elif char == "\\" and pattern[at : at + 1] in _ASSERTIONS:
            at += 1
            yield "assertion", pattern[at - 1]
        elif char == "\\" and pattern[at : at + 1] in _CLASSES:
            at += 1
            yield "class", "\\" + pattern[at - 1].lower()
        else:
            letter = pattern[at : at + 1] if char == "\\" else ""
            at += len(letter) + (letter == "c")
            if letter in _NUMERIC:
                at = _NUMERIC[letter].match(pattern, at).end()
            yield "character", pattern[start:at]


def regex_cost(pattern: str, *, fold_case: bool = False) -> int:
    """The transitions PostgreSQL's automaton for `pattern` would have, times what its assertions multiply.

    `fold_case` is the `i` flag: each letter is then two characters. Raises `RegexSyntaxNotCounted`
    for a pattern that opens with `***` or with an option that changes the syntax (`b`, `e`, `q`,
    `x`), whose text is not read the way it is counted here. An invalid pattern still gets a
    count; saying that it is invalid is left to Postgres.
    """
    at = 0
    if pattern.startswith("***"):
        raise RegexSyntaxNotCounted(pattern[:4])
    if options := _OPTIONS.match(pattern):
        if set(options[1]) & set("beqx"):
            raise RegexSyntaxNotCounted(options[0])
        fold_case, at = fold_case or "i" in options[1], options.end()
    tokens = list(_tokens(pattern, at))
    letter = 2 if fold_case else 1
    classes = {detail for kind, detail in tokens if kind == "class" and detail}
    if any(kind == "assertion" and detail in _WORD_EDGES for kind, detail in tokens):
        classes.add("\\w")
    # Each class can split every colour in two; each distinct character is a colour of its own.
    colours = min(2 ** len(classes) + letter * len({detail for kind, detail in tokens if kind == "character"}) + 2, _PLENTY)

    def cost(part: _Part) -> int:
        return min((part.inside + part.first) * part.run, _PLENTY)

    lookarounds, referable = 0, _position(1)
    # One frame per open group: its kind, its earlier alternatives, this alternative, the piece a repeat would apply to.
    frames: list[list] = [["", None, _NOTHING, None]]

    def close(frame: list) -> _Part:
        if frame[3] is not None:
            frame[2] = _then(frame[2], frame[3])
        return frame[2] if frame[1] is None else _either(frame[1], frame[2])

    for kind, detail in tokens:
        frame = frames[-1]
        if kind == "repeat":
            if frame[3] is not None:
                frame[3] = _repeated(frame[3], *detail)
            continue
        if frame[3] is not None:
            frame[2], frame[3] = _then(frame[2], frame[3]), None
        if kind == "open":
            frames.append([detail, None, _NOTHING, None])
        elif kind == "|":
            frame[1], frame[2] = frame[2] if frame[1] is None else _either(frame[1], frame[2]), _NOTHING
        elif kind == ")":
            if len(frames) == 1:
                continue
            group = close(frames.pop())
            if frame[0] in {"", "?:"}:
                referable = _widest(referable, group)
            else:
                # A lookaround is an automaton of its own, and one assertion where it stands.
                lookarounds, group = lookarounds + cost(group), _position(1, ways=1)
            frames[-1][3] = group
        elif kind == "reference":
            # PostgreSQL copies the group a back reference names; the widest group so far stands for whichever it is.
            frame[3] = referable
        elif kind == "assertion":
            frame[3] = _position(colours if detail in _WORD_EDGES else 1, ways=_ASSERTIONS.get(detail, 1))
        else:
            frame[3] = _position(colours if kind == "class" else letter)
    while len(frames) > 1:
        group = close(frames.pop())
        frames[-1][3] = group
    # With back references Postgres keeps an automaton for each stretch of the pattern between them
    # as well as the whole one, so each reference counts the pattern once more.
    references = sum(kind == "reference" for kind, _ in tokens)
    return min((cost(close(frames[0])) + lookarounds) * (1 + references), _PLENTY)

"""What Apple's on-device model needs before LoonInspect will use it (#1185).

From 1.8.0 the Apple card is used only where the Mac that runs `fm serve` has all three:

- macOS 27.2 or later;
- an Apple M2 or newer M-series chip;
- a context window of at least 8,192 tokens that LoonInspect has measured.

Three checks, judged apart, each with its own reason. When one fails or cannot be verified,
nothing is sent to the Apple card, nothing switches to another provider, and every other card
is untouched. The rule is about the Apple provider only.

**How each is verified.** `fm serve` reports none of the three (``app.ai.host_detect``):

- *Version and chip.* Read from this Mac when LoonInspect runs on the Mac that runs `fm serve`
  (a macOS process dialling a loopback address). A container cannot read them, so there the
  operator states them (``APPLE_FM_HOST_VERSION``, ``APPLE_FM_HOST_CHIP``), and a statement
  counts only for the endpoint it names (``APPLE_FM_HOST_ENDPOINT``, ``APPLE_FM_HOST_REACH``).
- *Window.* Measured through `fm serve` when an administrator chooses Check requirements
  (``measure``): made-up words only, one share-log row declaring nothing of the fleet. Only a
  Mac whose version and chip both pass is measured (``may_measure``): one already known to
  fail is sent nothing. The result is kept on the saved Apple card and counts only for what it
  was measured against (``binding``).

**Where it is asked.** The three places every Apple call already passes for the `pcc` refusal
(#738): the test box (``app.api.ai``), ``chosen_config`` (``app.api.changes_prompt``, which
eight features dial through) and the inventory-summary worker (``app.summaries.service``).
Each asks ``judge`` before its gate writes a share-log row. Asking sends nothing.

**Not sending by itself.** Whether a stored measurement still counts, and what happens when it
does not, is ``stored_window`` and nothing else: today an administrator chooses Check
requirements again. A build that measured by itself on first use would change that function.

The words an administrator reads on the card are the page's
(``frontend/src/features/ai/appleRequirementsCopy.ts``), chosen by each check's ``code``. The
sentences a refused feature shows are here (``refusal``). They name what failed and never the
Mac's version or chip: anyone who may use a feature reads them, and the values are the
Settings card's to show, behind ``system:read``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.ai import host_detect
from app.ai.adapters import AdapterError, CompletionRequest, build_request, complete, framework_window
from app.ai.providers import BUILTIN_APPLE, HostReach, Provider, Wire, effective_reach, presented_host
from app.core.ai import require_ai
from app.core.ai_usage import accepted, recorder
from app.core.config import settings

MIN_MACOS = (27, 2)
MIN_CHIP_GENERATION = 2
MIN_WINDOW_TOKENS = 8192

FEATURE = "apple_requirements_check"

# A word no fleet has. Repeated, `fm serve` counts one token a word (measured on macOS 27.3,
# 2026-12-19: n words cost 56 + n prompt tokens, from 1 word to 8,135). ``measure`` confirms
# that count on the endpoint in hand before it relies on it.
MADE_UP_WORD = "pebble"
_CALIBRATION_WORDS = (1, 101)
# What `fm serve` answers to a prompt past its window: HTTP 500 on macOS 27.3 (measured
# 2026-12-19; the body names no size). The others are what an OpenAI-compatible server
# conventionally answers to a prompt that is too long. None of them says "too long" by itself,
# a 500 least of all, so one such answer is never a verdict: ``measure`` asks again.
_REFUSED_STATUSES = frozenset({400, 413, 422, 500})

PASS, FAIL, UNVERIFIED = "pass", "fail", "unverified"
THIS_MAC, STATEMENT = "this_mac", "statement"

_VERSION = re.compile(r"(\d{1,3})(?:\.(\d{1,3}))?(?:\.\d{1,3})?")
# `sysctl -n machdep.cpu.brand_string` prints "Apple M4 Max". An operator may type "M2 Pro".
_M_SERIES = re.compile(r"(?:apple\s+)?m(\d{1,3})\b", re.IGNORECASE)
# The other chips a Mac can report, as the same command prints them ("Apple A18 Pro",
# "Intel(R) Core(TM) i9-9980HK CPU @ 2.40GHz"). A statement in one of these forms is read, and
# fails. Anything else an operator typed ("M2Pro", "Apple Silicon M2") is not a chip that fails
# but a statement that cannot be read.
_OTHER_CHIP = re.compile(r"(?:apple\s+a\d|intel\b)", re.IGNORECASE)
_SHOWN_CHARS = 64


@dataclass(frozen=True)
class Card:
    """The endpoint a judgment is about: the base URL as judged, the reach in effect, the model."""

    base_url: str
    host_reach: str
    model: str


def card_of(base_url: str, host_reach: Any, model: str) -> Card:
    reach = effective_reach(Provider.apple_fm, HostReach(host_reach) if host_reach else None)
    return Card(base_url=base_url, host_reach=reach.value, model=model)


@dataclass(frozen=True)
class Check:
    """One requirement's verdict. ``code`` names the line the card shows for it."""

    name: str  # macos | chip | window
    state: str  # pass | fail | unverified
    code: str
    value: str | None = None  # the version or chip judged
    source: str | None = None  # this_mac | statement
    measured_at: str | None = None


@dataclass(frozen=True)
class Requirements:
    native: bool
    macos: Check
    chip: Check
    window: Check

    @property
    def checks(self) -> tuple[Check, Check, Check]:
        return self.macos, self.chip, self.window

    @property
    def met(self) -> bool:
        return all(check.state == PASS for check in self.checks)

    @property
    def window_tokens(self) -> int | None:
        """The window a caller may budget against: the measured minimum, and only with all three met."""
        return MIN_WINDOW_TOKENS if self.met else None


class AppleRequirementsUnmet(HTTPException):
    """A feature's call to the Apple card, refused before its share-log row. A 409 carrying the
    sentence, as the `pcc` refusal is; a class of its own so Explain can name its reason."""

    def __init__(self, sentence: str) -> None:
        super().__init__(status_code=409, detail=sentence)


def _shown(text: str) -> str:
    return " ".join(text.split())[:_SHOWN_CHARS]


def _macos_numbers(version: str) -> tuple[int, int] | None:
    match = _VERSION.fullmatch(version.strip())
    return (int(match.group(1)), int(match.group(2) or 0)) if match else None


def _macos_check(native: bool, version: str, stated_elsewhere: bool = False) -> Check:
    """The version requirement. Unverified has a code for each way of not knowing: this Mac
    could not be read, nothing is stated, the statement is about another endpoint, or the
    statement is there and cannot be read. Each has its own line and its own remedy."""
    numbers = _macos_numbers(version)
    source = THIS_MAC if native else STATEMENT
    if numbers is None:
        if native:
            return Check("macos", UNVERIFIED, "macos_unreadable")
        if version.strip():
            return Check("macos", UNVERIFIED, "macos_statement_unreadable", _shown(version), STATEMENT)
        return Check("macos", UNVERIFIED, "macos_stated_elsewhere" if stated_elsewhere else "macos_not_stated")
    if numbers < MIN_MACOS:
        return Check("macos", FAIL, "macos_too_old", _shown(version), source)
    return Check("macos", PASS, "macos_ok", _shown(version), source)


def _chip_check(native: bool, chip: str, stated_elsewhere: bool = False) -> Check:
    """The chip requirement, with the same ways of not knowing as ``_macos_check``. What this Mac
    reports is its chip, whatever it says. What an operator typed is a chip only in a form the
    command prints (``_M_SERIES``, ``_OTHER_CHIP``); otherwise it is a statement to correct."""
    chip = _shown(chip)
    source = THIS_MAC if native else STATEMENT
    if not chip:
        if native:
            return Check("chip", UNVERIFIED, "chip_unreadable")
        return Check("chip", UNVERIFIED, "chip_stated_elsewhere" if stated_elsewhere else "chip_not_stated")
    match = _M_SERIES.match(chip)
    if match is None and not native and not _OTHER_CHIP.match(chip):
        return Check("chip", UNVERIFIED, "chip_statement_unreadable", chip, STATEMENT)
    if match is None or int(match.group(1)) < MIN_CHIP_GENERATION:
        return Check("chip", FAIL, "chip_too_old", chip, source)
    return Check("chip", PASS, "chip_ok", chip, source)


def binding(card: Card, macos: str, chip: str) -> dict[str, str]:
    """What a window measurement is bound to, in the one place that says so: the base URL, the
    reach, the model, the macOS version and the chip. macOS by major.minor: Apple changes the
    window in a minor release (27.1 to 27.2), and a patch update (27.3 to 27.3.1) keeps it."""
    numbers = _macos_numbers(macos)
    return {
        "base_url": card.base_url,
        "host_reach": card.host_reach,
        "model": card.model,
        "macos": f"{numbers[0]}.{numbers[1]}" if numbers else "",
        "chip": _shown(chip),
    }


def may_measure(macos: str, chip: str) -> bool:
    """Whether Check requirements may dial `fm serve` at all: only for a Mac whose version and
    chip both pass. One already known to fail is sent nothing, since no window could make it
    qualify, and one whose version or chip is unknown has nothing to bind a measurement to."""
    return _macos_check(True, macos).state == PASS and _chip_check(True, chip).state == PASS


def stored_window(stored: dict | None, bound: dict[str, str], others_pass: bool = True) -> Check:
    """Whether the measurement kept on the saved card still counts, and what happens when it
    does not. It counts only for the exact ``binding`` it was taken against, and only while the
    version and the chip both pass (``others_pass``): until they do, the window is not measured
    and says that it waits for them. Otherwise the window is unverified and the card sends
    nothing until an administrator chooses Check requirements: LoonInspect does not measure by
    itself, because that is a request nobody asked for (#1185)."""
    if not others_pass:
        return Check("window", UNVERIFIED, "window_waits")
    kept = stored if isinstance(stored, dict) else {}
    if not bound["macos"] or not bound["chip"] or kept.get("binding") != bound:
        return Check("window", UNVERIFIED, "window_not_measured")
    measured_at = kept.get("measured_at") if isinstance(kept.get("measured_at"), str) else None
    if kept.get("outcome") == "at_least":
        return Check("window", PASS, "window_ok", measured_at=measured_at)
    if kept.get("outcome") == "smaller":
        return Check("window", FAIL, "window_too_small", measured_at=measured_at)
    return Check("window", UNVERIFIED, "window_not_measured")


async def host_facts(card: Card) -> tuple[bool, str, str]:
    """``(native, macos, chip)`` for the Mac that runs `fm serve` at ``card``: read from this Mac,
    or the operator's statement when it is about this endpoint, or two empty strings."""
    if (card.base_url == BUILTIN_APPLE and host_detect.is_native_mac_app()) or host_detect.on_this_mac(card.base_url):
        return True, host_detect.mac_version(), await host_detect.mac_chip()
    if not _statement_covers(card):
        return False, "", ""
    return False, settings.apple_fm_host_version.strip(), settings.apple_fm_host_chip.strip()


def _statement_covers(card: Card) -> bool:
    """Whether the operator's statement is about ``card``: the same base URL, reached the same way."""
    stated_reach = HostReach(settings.apple_fm_host_reach)
    return settings.apple_fm_host_endpoint.rstrip("/") == card.base_url and presented_host(
        HostReach(card.host_reach), card.base_url
    ) == presented_host(stated_reach, card.base_url)


def _stated_elsewhere(card: Card) -> bool:
    """A statement exists and names another endpoint or reach: not missing, but not about this card."""
    return bool(settings.apple_fm_host_endpoint.strip()) and not _statement_covers(card)


async def judge(card: Card, stored: dict | None) -> Requirements:
    """The three checks for ``card``, against the measurement its saved card holds. Sends nothing."""
    native, macos, chip = await host_facts(card)
    # Asked only when a fact is missing: it chooses between two lines for the same unknown.
    elsewhere = not native and not (macos and chip) and _stated_elsewhere(card)
    macos_check, chip_check = _macos_check(native, macos, elsewhere), _chip_check(native, chip, elsewhere)
    return Requirements(
        native=native,
        macos=macos_check,
        chip=chip_check,
        window=stored_window(stored, binding(card, macos, chip), macos_check.state == PASS and chip_check.state == PASS),
    )


# --- the sentence a refused feature shows --------------------------------------------------------

_MACOS_UNVERIFIED = "the macOS version of the Mac that runs fm serve could not be verified"
_CHIP_UNVERIFIED = "the chip of the Mac that runs fm serve could not be verified"
_WHAT_FAILED = {
    "macos_too_old": "the Mac that runs fm serve is on a macOS older than 27.2",
    "macos_unreadable": _MACOS_UNVERIFIED,
    "macos_not_stated": _MACOS_UNVERIFIED,
    "macos_stated_elsewhere": _MACOS_UNVERIFIED,
    "macos_statement_unreadable": _MACOS_UNVERIFIED,
    "chip_too_old": "the Mac that runs fm serve does not have an M2 or newer M-series chip",
    "chip_unreadable": _CHIP_UNVERIFIED,
    "chip_not_stated": _CHIP_UNVERIFIED,
    "chip_stated_elsewhere": _CHIP_UNVERIFIED,
    "chip_statement_unreadable": _CHIP_UNVERIFIED,
    "window_waits": "its context window is not measured while another requirement is not met",
    "window_not_measured": "its context window has not been measured for this endpoint, model, macOS version and chip",
    "window_too_small": "fm serve refused a request of 8,192 tokens, so its context window is too small",
}
_REFUSAL = (
    "Nothing was sent to Apple's on-device model: {what}. Settings › AI shows all three requirements on the "
    "Apple Foundation Models card. Another provider can be chosen there; LoonInspect does not switch by itself."
)


def refusal(requirements: Requirements) -> str | None:
    """What failed, why, and where to look (docs/diagnosability.md rule 3): the first check that
    does not pass, in the order the card lists them. None when all three pass. The sentence
    carries no version and no chip name: it goes to whoever asked the feature."""
    for check in requirements.checks:
        if check.state != PASS:
            return _REFUSAL.format(what=_WHAT_FAILED[check.code])
    return None


async def refuse_unless_met(card: Card, stored: dict | None) -> None:
    """Raise ``AppleRequirementsUnmet`` unless all three hold. For a route about to dial the card."""
    sentence = refusal(await judge(card, stored))
    if sentence:
        if card.base_url == BUILTIN_APPLE:
            sentence = sentence.replace("the Mac that runs fm serve", "this Mac").replace(
                "fm serve refused a request of 8,192 tokens", "the built-in model supports fewer than 8,192 tokens"
            )
        raise AppleRequirementsUnmet(sentence)


# --- the measurement -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Measurement:
    """``at_least``: `fm serve` accepted 8,191 prompt tokens and one more to answer with.
    ``smaller``: it refused them twice, and answered a small request in between.
    ``unmeasurable``: neither could be shown, and ``reason`` says why, safe to show verbatim."""

    outcome: str
    reason: str | None = None


def _unmeasurable(reason: str) -> Measurement:
    return Measurement("unmeasurable", reason)


async def measure(db, card: Card, config, *, wire: Wire, destination: str, host: str | None, key, transport) -> Measurement:
    """Measure whether `fm serve` at ``card`` has a window of at least 8,192 tokens.

    Three requests of made-up words, each asking for one token back (`max_completion_tokens`,
    which `fm serve` honours; it ignores `max_tokens`). Two small ones, a hundred words apart,
    confirm that this endpoint counts one token a word and show its fixed overhead. Only then is
    the third sized to exactly 8,191 prompt tokens. Accepted, the window is at least 8,192.

    Refused, it may be smaller, and one refusal does not show it: `fm serve` answers 500 past its
    window with no size in the body, and a 500 can mean anything. So a small request is sent
    again and must be answered, and the large one is sent again and must be refused again. Only
    then is the window "smaller". That is at most five requests, and five only on this path.
    Anything else, including a count that does not add up, is "could not be measured" and never
    a verdict, so a Mac that qualifies is not told its window is too small.

    The gate is asked first: the flag, the consent, and one share-log row that declares nothing
    of the fleet and names the model. Each request is metered in AI Activity."""
    await require_ai(db, feature=FEATURE, destination=destination, carries_no_fleet_data=True, model=card.model)

    async def prompt_tokens(words: int) -> int | None:
        request = CompletionRequest(
            base_url=card.base_url,
            model=card.model,
            prompt=" ".join([MADE_UP_WORD] * words),
            serial=True,
            api_key=key,
            max_tokens=1,
            temperature=0,
            host_header=host,
            record_usage=recorder(db, FEATURE, Provider.apple_fm.value, card.model, config=config),
        )

        async def one_token_back() -> dict[str, Any]:
            return {**build_request(wire, request)[2], "max_completion_tokens": 1}

        result = await complete(wire, request, transport=transport, prepare_body=one_token_back)
        await accepted(result)
        return result.input_tokens

    if card.base_url == BUILTIN_APPLE:
        try:
            sufficient = await framework_window()
            if sufficient is not None:
                return Measurement("at_least" if sufficient else "smaller")
            # The macOS 27.3 session uses a 56-token template. Require the real
            # input count, so a change in the template cannot yield a false pass.
            tokens = await prompt_tokens(MIN_WINDOW_TOKENS - 1 - 56)
            if tokens != MIN_WINDOW_TOKENS - 1:
                return _unmeasurable("Apple could not confirm the 8,192-token window. Update the Mac app or choose fm serve.")
            return Measurement("at_least")
        except AdapterError as exc:
            return _unmeasurable(exc.message)

    few, more = _CALIBRATION_WORDS
    try:
        counted_few, counted_more = await prompt_tokens(few), await prompt_tokens(more)
    except AdapterError as exc:
        return _unmeasurable(exc.message)
    if counted_few is None or counted_more is None:
        return _unmeasurable(
            "fm serve did not report how many tokens a request used, so the measuring request could not be sized."
        )
    if counted_more - counted_few != more - few:
        return _unmeasurable(
            f"fm serve counted {counted_more - counted_few} tokens for {more - few} added words, "
            "so the measuring request could not be sized."
        )
    words = MIN_WINDOW_TOKENS - 1 - (counted_few - few)
    if words < 1:
        return _unmeasurable(
            f"fm serve counted {counted_few} tokens for a one-word request, more than the request to measure with."
        )

    def refused(exc: AdapterError) -> bool:
        return exc.kind == "http_status" and exc.status in _REFUSED_STATUSES

    try:
        counted = await prompt_tokens(words)
    except AdapterError as first:
        if not refused(first):
            return _unmeasurable(first.message)
        once = f"fm serve refused the measuring request once (HTTP {first.status})"
        try:
            await prompt_tokens(few)
        except AdapterError as exc:
            return _unmeasurable(
                f"{once} and then did not answer a one-word request, so the refusal says nothing about its window. {exc.message}"
            )
        try:
            await prompt_tokens(words)
        except AdapterError as exc:
            if refused(exc):
                return Measurement("smaller")
            return _unmeasurable(f"{once}, and the second try failed another way. {exc.message}")
        return _unmeasurable(f"{once} and accepted it the second time, so its window could not be measured.")
    if counted is None or counted < MIN_WINDOW_TOKENS - 1:
        return _unmeasurable(
            f"fm serve accepted the measuring request and reported {counted if counted is not None else 'no'} "
            f"prompt tokens, not the {MIN_WINDOW_TOKENS - 1:,} sent."
        )
    return Measurement("at_least")


def to_store(card: Card, macos: str, chip: str, measurement: Measurement, now: datetime | None = None) -> dict | None:
    """The saved card's record of a measurement, or None when there is nothing to keep: a
    measurement that could not finish is no verdict, and one for a Mac whose version or chip
    does not pass could never count (``stored_window``)."""
    if measurement.outcome not in ("at_least", "smaller") or not may_measure(macos, chip):
        return None
    return {
        "binding": binding(card, macos, chip),
        "outcome": measurement.outcome,
        "tokens": MIN_WINDOW_TOKENS,
        "measured_at": (now or datetime.now(UTC)).isoformat(),
    }

"""Every serial number under `backend/app/` is a made-up one.

Everything under `app/` ships: it is copied into the image, and the Prompt bar's instructions
(`app/ai/changes_prompt.py`, `SYSTEM_INSTRUCTION`) go as the system message of every question,
to whichever AI provider an installation has saved. A serial number names one Mac to Apple, to
Jamf support and to an Apple Business Manager lookup, so a serial in an example, a docstring or
a comment there must be one nobody's Mac carries. A real fleet's values belong in a local
database, never in source.

Source is read as text, not imported, in the spirit of `tests/test_ai_structure.py`: a comment
counts as much as a string. The check is for the literal shape Apple prints and Jamf reports; a
serial typed in lower case or broken up by dashes is not caught. Pure; no database, no network.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_APP = _ROOT / "backend" / "app"

# Apple's two serial shapes: 12 capitals and digits (2010 to 2021) or 10 (since), with at
# least one of each. Bounded by anything but a letter, a digit or an underscore, so a constant
# such as `MAX_REPLY_TOKENS` is not read as one. Capitals only, which is what keeps the scan
# off the codebase's hex digests and Alembic ids (lower case) and Apple's model identifiers
# (`MacBookPro18`, mixed case).
SERIAL = re.compile(r"(?<![A-Za-z0-9_])(?=[A-Z0-9]*[0-9])(?=[A-Z0-9]*[A-Z])(?:[A-Z0-9]{12}|[A-Z0-9]{10})(?![A-Za-z0-9_])")

# The serial-shaped values allowed under app/, each with the reason it may stay. A value goes
# here only once someone has checked it is not a Mac's; a test below fails on an entry nothing
# uses any more, so the list stays as short as the code needs.
MADE_UP = {
    "TESTMAC001": "the Prompt bar's second example, and the guards' docstrings that quote it",
    "TESTMAC002": "a second Mac, in the comment over the Prompt bar's instructions",
    "C02XL0ABJG5H": (
        "the Prompt bar's 12-character example since #433, written for the instructions and "
        "carried by no fleet data in the repository; changing it changes the measured instructions"
    ),
}


def _rel(path: Path) -> str:
    return path.relative_to(_ROOT).as_posix()


def _shipped_text() -> dict[str, str]:
    """Every file under backend/app that reads as text, keyed by its path in the repository."""
    found = {}
    for path in sorted(_APP.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        try:
            found[_rel(path)] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return found


def _serials() -> list[tuple[str, int, str]]:
    return [
        (name, number, match.group(0))
        for name, text in _shipped_text().items()
        for number, line in enumerate(text.splitlines(), 1)
        for match in SERIAL.finditer(line)
    ]


@pytest.mark.parametrize("text", ["TESTMAC001", "C02XL0ABJG5H", "on TESTMAC001?", '"search":"TESTMAC001"', "(ZZ12345678)"])
def test_the_shape_is_a_serial(text: str) -> None:
    assert SERIAL.search(text), text


@pytest.mark.parametrize(
    "text",
    [
        "a7c21e9f4b83",  # an Alembic revision
        "8d13794e32f8",
        "promptSha256",
        "MacBookPro18",  # a model identifier
        "NOT_ENCRYPTED",  # a Jamf enum value
        "SUBJECT_COMPUTER",
        "CVE-2024-3400",
        "SERIALNUMBER",  # letters only
        "202609141657",  # digits only
        "TESTMAC0001",  # eleven
        "TESTMAC00001X",  # thirteen
    ],
)
def test_the_shape_is_not_a_hex_id_a_constant_or_a_model(text: str) -> None:
    assert not SERIAL.search(text), text


def test_the_scan_still_reaches_the_prompt_bar() -> None:
    """A vacuity guard: a scan that reached nothing would pass the test below."""
    texts = _shipped_text()
    assert "backend/app/ai/changes_prompt.py" in texts and len(texts) >= 200, f"the scan read {len(texts)} files"
    # A bare bool, so a failure here cannot print what the scan found.
    reached = "TESTMAC001" in {value for _, _, value in _serials()}
    assert reached, "the scan no longer finds the Prompt bar's example serial"


def test_every_serial_under_app_is_a_made_up_one() -> None:
    """Each value is shown by its first four characters only, so a CI log does not repeat it."""
    unknown = [f"{name}:{number}: {value[:4]}…" for name, number, value in _serials() if value not in MADE_UP]
    assert not unknown, (
        "A serial-number-shaped value is in code that ships, and is not one of this file's made-up "
        f"ones: {unknown}. backend/app goes into every image, and an AI instruction goes to every "
        "provider an installation saves, so a real Mac's serial there is published. Replace it with "
        "TESTMAC001 or TESTMAC002, or with a new value that reads as made up and add that to "
        "MADE_UP in tests/test_made_up_serials.py with where it is used. If it is not a serial at "
        "all (an id or a constant), add it to MADE_UP with what it is."
    )


def test_every_made_up_value_is_still_used() -> None:
    """The list holds what the code needs and nothing more: an entry nothing uses is removed,
    so the next reader does not take it for a value someone still relies on."""
    used = {value for _, _, value in _serials()}
    stale = sorted(value for value in MADE_UP if value not in used)
    assert not stale, f"MADE_UP lists values nothing under backend/app carries: {stale}. Remove them from the list."

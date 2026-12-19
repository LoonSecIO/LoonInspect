"""Detecting Docker Desktop on macOS from inside the container (#319): a table over
the strings a real probe container produced on 2026-09-05, plus the off-Linux path.

And what is read about the Mac that runs `fm serve`, with the three requirements judged from
it (#1185): each one passing at its minimum, each one failing by itself with its own reason.
The measurement and the routes are in `tests/test_apple_requirements_db.py`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.ai import host_detect
from app.ai.host_detect import detect, read_host_detection
from app.core import apple_requirements as requirements
from app.core.config import settings

LINUXKIT = "Linux version 6.12.76-linuxkit (root@buildkitsandbox) (gcc (Alpine 15.2.0) 15.2.0, GNU ld (GNU Binutils) 2.45) #1 SMP"
WSL2 = "Linux version 5.15.167.4-microsoft-standard-WSL2 (root@f9c826d24240)"
WSL2 += " (gcc (GCC) 11.2.0) #1 SMP"
ORBSTACK = "Linux version 6.14.0-orbstack-00299-g1234567 (root@orbstack) (gcc 14) #1 SMP"
UBUNTU = "Linux version 6.8.0-45-generic (buildd@lcy02-amd64-047) (x86_64-linux-gnu-gcc-13)"
UBUNTU += " #45-Ubuntu SMP"

APPLE_CPU = "processor\t: 0\nBogoMIPS\t: 48.00\nCPU implementer\t: 0x61\nCPU architecture: 8\n"
APPLE_CPU += "CPU variant\t: 0x0\nCPU part\t: 0x000\n"
ARM_CPU = "processor\t: 0\nCPU implementer\t: 0x41\nCPU part\t: 0xd0c\n"
INTEL_CPU = "processor\t: 0\nvendor_id\t: GenuineIntel\nmodel name\t: Intel(R) Core(TM) i9\n"


@pytest.mark.parametrize(
    ("proc_version", "cpuinfo", "runtime", "host_os", "apple_silicon", "full_match"),
    [
        (LINUXKIT, APPLE_CPU, "docker_desktop", "macos", True, True),
        # Intel Mac or Windows on the Hyper-V backend: Docker Desktop, host unknown.
        (LINUXKIT, INTEL_CPU, "docker_desktop", "unknown", False, False),
        (WSL2, INTEL_CPU, "wsl2", "unknown", False, False),
        (ORBSTACK, APPLE_CPU, "orbstack", "macos", True, False),
        # Colima, Podman, Engine: a plain distro kernel says nothing about the host.
        (UBUNTU, APPLE_CPU, "unknown", "unknown", True, False),
        (UBUNTU, ARM_CPU, "unknown", "unknown", False, False),
        ("", "", "unknown", "unknown", False, False),
    ],
)
def test_the_table(proc_version, cpuinfo, runtime, host_os, apple_silicon, full_match):
    d = detect(proc_version, cpuinfo, alias_resolves=True)
    assert (d.runtime, d.host_os, d.apple_silicon, d.docker_desktop_on_macos) == (runtime, host_os, apple_silicon, full_match)


def test_the_evidence_names_what_was_seen():
    d = detect(LINUXKIT, APPLE_CPU, alias_resolves=True)
    assert d.evidence["kernel"] == "6.12.76-linuxkit"
    assert d.evidence["cpuImplementer"] == "0x61"
    assert d.evidence["alias"] == "host.docker.internal resolves"
    absent = detect("", "", alias_resolves=False)
    assert absent.evidence["kernel"] == "(unreadable)"
    assert absent.evidence["cpuImplementer"] == "(absent)"
    assert absent.evidence["alias"].endswith("does not resolve")


async def test_off_linux_reads_as_unknown_not_as_an_error(tmp_path):
    d = await read_host_detection(
        proc_version_path=str(tmp_path / "no-version"),
        cpuinfo_path=str(tmp_path / "no-cpuinfo"),
        resolve=lambda _alias: False,
    )
    assert d.runtime == "unknown"
    assert d.alias_resolves is False


# --- the Mac that runs fm serve, and Apple's three requirements (#1185) --------------------------

LOCAL = "http://127.0.0.1:1976/v1"
ALIAS = "http://host.docker.internal:1976/v1"


@pytest.mark.parametrize(
    ("system", "base_url", "this_mac"),
    [
        ("Darwin", LOCAL, True),
        ("Darwin", "http://localhost:1976/v1", True),
        ("Darwin", "http://[::1]:1976/v1", True),
        ("Darwin", "http://127.0.0.1:8080/v1", True),  # fm serve --port: still this Mac.
        ("Darwin", "http://127.4.5.6:1976/v1", True),
        ("Darwin", "http://10.0.0.7:1976/v1", False),
        ("Darwin", "https://mac-mini.example.com/v1", False),
        ("Darwin", ALIAS, False),
        ("Linux", LOCAL, False),  # A container's loopback is its own.
        ("Linux", ALIAS, False),
    ],
)
def test_fm_serve_is_on_this_mac_only_for_a_macos_process_dialling_loopback(monkeypatch, system, base_url, this_mac):
    monkeypatch.setattr(host_detect.platform, "system", lambda: system)
    assert host_detect.on_this_mac(base_url) is this_mac


async def test_the_chip_is_read_once_and_a_failed_read_is_asked_again(monkeypatch):
    printed = iter(
        [
            subprocess.CompletedProcess([], 1, stdout="", stderr="sysctl: unknown oid"),
            OSError("no sysctl"),
            subprocess.CompletedProcess([], 0, stdout="Apple M2 Pro\n", stderr=""),
        ]
    )
    asked = []

    def run(command, **_options):
        asked.append(command)
        answer = next(printed)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(host_detect, "_chip", "")
    monkeypatch.setattr(host_detect.subprocess, "run", run)
    assert [await host_detect.mac_chip() for _ in range(4)] == ["", "", "Apple M2 Pro", "Apple M2 Pro"]
    assert asked == [[host_detect.SYSCTL, "-n", "machdep.cpu.brand_string"]] * 3


def _stored(card, macos, chip, outcome="at_least"):
    """A measurement as it is stored, bound to this Mac. Written out, since `to_store` keeps none
    for a Mac that fails and these tests leave one on such a Mac to show it does not count."""
    return {
        "binding": requirements.binding(card, macos, chip),
        "outcome": outcome,
        "tokens": requirements.MIN_WINDOW_TOKENS,
        "measured_at": "2026-12-19T06:35:01+00:00",
    }


async def _judged(monkeypatch, *, macos, chip, stored=..., native=True, base_url=LOCAL):
    """The real judgment for a Mac with this version and chip: read from it when ``native``, stated for
    ``ALIAS`` otherwise. ``stored`` defaults to a passing measurement taken on that same Mac."""
    card = requirements.card_of(base_url, None, "system")
    monkeypatch.setattr(host_detect.platform, "system", lambda: "Darwin" if native else "Linux")
    monkeypatch.setattr(host_detect.platform, "mac_ver", lambda: (macos, ("", "", ""), "arm64"))
    monkeypatch.setattr(host_detect, "_chip", chip)
    monkeypatch.setattr(host_detect.subprocess, "run", lambda *_a, **_k: subprocess.CompletedProcess([], 1, "", ""))
    for name, value in (("endpoint", ALIAS), ("reach", "docker_desktop"), ("version", macos), ("chip", chip)):
        monkeypatch.setattr(settings, f"apple_fm_host_{name}", "" if native and name != "reach" else value)
    if stored is ...:
        stored = _stored(card, macos, chip)
    return await requirements.judge(card, stored)


@pytest.mark.parametrize("native", [True, False])
@pytest.mark.parametrize(
    ("macos", "chip"),
    [
        ("27.2", "Apple M2"),
        ("27.3.1", "Apple M4 Max"),
        ("28.0", "Apple M10 Ultra"),
        # Numbers, not text and not a decimal: 27.10 comes after 27.2, and 100.0 after 27.2.
        ("27.10", "Apple M2"),
        ("27.10.1", "Apple M12"),
        ("100.0", "Apple M2"),
    ],
)
async def test_all_three_met_at_the_minimum_and_above(monkeypatch, real_apple_requirements, native, macos, chip):
    judged = await _judged(monkeypatch, macos=macos, chip=chip, native=native, base_url=LOCAL if native else ALIAS)
    assert judged.met and judged.native is native and judged.window_tokens == 8192
    assert [check.code for check in judged.checks] == ["macos_ok", "chip_ok", "window_ok"]
    assert {judged.macos.source, judged.chip.source} == {"this_mac" if native else "statement"}
    assert (judged.macos.value, judged.chip.value) == (macos, chip)
    assert requirements.refusal(judged) is None


OLD_MACOS = "the Mac that runs fm serve is on a macOS older than 27.2"
OLD_CHIP = "the Mac that runs fm serve does not have an M2 or newer M-series chip"


@pytest.mark.parametrize("native", [True, False])
@pytest.mark.parametrize(
    ("facts", "failed", "code", "says"),
    [
        ({"macos": "27.1"}, "macos", "macos_too_old", OLD_MACOS),
        ({"macos": "27.1.9"}, "macos", "macos_too_old", OLD_MACOS),
        ({"macos": "27.0"}, "macos", "macos_too_old", OLD_MACOS),
        ({"macos": "26.4"}, "macos", "macos_too_old", OLD_MACOS),
        ({"macos": "26.10"}, "macos", "macos_too_old", OLD_MACOS),  # Later than 26.2, and still not 27.
        ({"macos": "27"}, "macos", "macos_too_old", OLD_MACOS),
        ({"chip": "Apple M1"}, "chip", "chip_too_old", OLD_CHIP),
        ({"chip": "Apple M1 Max"}, "chip", "chip_too_old", OLD_CHIP),
        ({"chip": "Apple A18 Pro"}, "chip", "chip_too_old", OLD_CHIP),  # As ruled: M-series only.
        ({"chip": "Intel(R) Core(TM) i9-9980HK CPU @ 2.40GHz"}, "chip", "chip_too_old", OLD_CHIP),
        (
            {"outcome": "smaller"},
            "window",
            "window_too_small",
            "refused a request of 8,192 tokens, so its context window is too small",
        ),
        ({"stored": None}, "window", "window_not_measured", "its context window has not been measured for this endpoint"),
        ({"stored": {"tokens": 8192}}, "window", "window_not_measured", "has not been measured"),
        ({"stored": "8192"}, "window", "window_not_measured", "has not been measured"),
    ],
)
async def test_each_requirement_fails_by_itself_and_names_itself(
    monkeypatch, real_apple_requirements, native, facts, failed, code, says
):
    mac = {"macos": "27.2", "chip": "Apple M2"} | {key: facts[key] for key in ("macos", "chip") if key in facts}
    card = requirements.card_of(LOCAL if native else ALIAS, None, "system")
    stored = facts["stored"] if "stored" in facts else _stored(card, **mac, outcome=facts.get("outcome", "at_least"))
    judged = await _judged(monkeypatch, **mac, stored=stored, native=native, base_url=card.base_url)
    assert not judged.met and judged.window_tokens is None
    # One check fails, with one reason. When it is the version or the chip, the window is not
    # failing beside it: it waits, because a Mac that fails is not measured, and a measurement
    # left on the card for that very Mac does not count.
    states = {check.name: (check.state, check.code) for check in judged.checks if check.state != "pass"}
    waits = {} if failed == "window" else {"window": ("unverified", "window_waits")}
    assert states == {failed: ("unverified" if code == "window_not_measured" else "fail", code)} | waits
    sentence = requirements.refusal(judged)
    assert sentence == requirements._REFUSAL.format(what=requirements._WHAT_FAILED[code]) and says in sentence
    assert sentence.startswith("Nothing was sent to Apple's on-device model: ")
    assert "Apple Foundation Models card" in sentence and sentence.endswith("LoonInspect does not switch by itself.")
    # The sentence goes to whoever asked a feature. The Mac's version and chip stay on the Settings card.
    assert mac["macos"] not in sentence.replace("27.2 or later", "").replace("older than 27.2", "")
    assert mac["chip"] not in sentence and "Intel" not in sentence and "A18" not in sentence


@pytest.mark.parametrize(
    ("native", "macos", "chip", "codes"),
    [
        (True, "", "Apple M2", ["macos_unreadable", "chip_ok"]),
        (True, "Sequoia", "Apple M2", ["macos_unreadable", "chip_ok"]),
        (True, "27.2", "", ["macos_ok", "chip_unreadable"]),
        (False, "", "Apple M2", ["macos_not_stated", "chip_ok"]),
        (False, "27.2", "", ["macos_ok", "chip_not_stated"]),
        (False, "", "", ["macos_not_stated", "chip_not_stated"]),
        # A statement that is there and cannot be read is not a missing one, and not a chip that fails.
        (False, "27.2 beta", "Apple M2", ["macos_statement_unreadable", "chip_ok"]),
        (False, "Tahoe", "Apple M2", ["macos_statement_unreadable", "chip_ok"]),
        (False, "27,2", "Apple M2", ["macos_statement_unreadable", "chip_ok"]),
        (False, "27.2", "M2Pro", ["macos_ok", "chip_statement_unreadable"]),
        (False, "27.2", "Apple Silicon M2", ["macos_ok", "chip_statement_unreadable"]),
        (False, "27.2", "arm64", ["macos_ok", "chip_statement_unreadable"]),
        (False, "27.2 beta", "M2Pro", ["macos_statement_unreadable", "chip_statement_unreadable"]),
    ],
)
async def test_a_version_or_chip_that_cannot_be_read_is_unverified_never_assumed(
    monkeypatch, real_apple_requirements, native, macos, chip, codes
):
    card = requirements.card_of(LOCAL if native else ALIAS, None, "system")
    # A measurement taken when both were known: it cannot count while either is unknown.
    judged = await _judged(
        monkeypatch, macos=macos, chip=chip, native=native, base_url=card.base_url, stored=_stored(card, "27.2", "Apple M2")
    )
    assert [check.code for check in judged.checks] == [*codes, "window_waits"]
    assert {check.state for check in judged.checks if not check.code.endswith("_ok")} == {"unverified"}
    assert not judged.met and "could not be verified" in requirements.refusal(judged)
    # An unreadable statement is shown back to the operator on its own line, never in the refusal.
    for check in (judged.macos, judged.chip):
        if check.code.endswith("statement_unreadable"):
            assert check.value in (macos, chip) and check.source == "statement"
            assert check.value not in requirements.refusal(judged)
    assert not requirements.may_measure(macos, chip)
    assert requirements.to_store(card, macos, chip, requirements.Measurement("at_least")) is None


@pytest.mark.parametrize(
    ("stated", "codes"),
    [
        # Nothing stated at all.
        ({"endpoint": "", "version": "", "chip": ""}, ["macos_not_stated", "chip_not_stated"]),
        # The endpoint is this card's and the two values are missing.
        ({"version": "", "chip": ""}, ["macos_not_stated", "chip_not_stated"]),
        ({"chip": ""}, ["macos_ok", "chip_not_stated"]),
        # A statement that names another endpoint, or the same address reached another way.
        ({"endpoint": "http://host.docker.internal:1977/v1"}, ["macos_stated_elsewhere", "chip_stated_elsewhere"]),
        ({"reach": "custom"}, ["macos_stated_elsewhere", "chip_stated_elsewhere"]),
    ],
)
@pytest.mark.parametrize("system", ["Linux", "Darwin"])
async def test_a_missing_statement_and_one_about_another_endpoint_read_differently(
    monkeypatch, real_apple_requirements, system, stated, codes
):
    """In a container, and in the Mac app when its card names an address that is not this Mac's:
    both go by the operator's statement, and neither line may say which of the two it is."""
    monkeypatch.setattr(host_detect.platform, "system", lambda: system)
    for name, value in ({"endpoint": ALIAS, "reach": "docker_desktop", "version": "27.2", "chip": "Apple M2"} | stated).items():
        monkeypatch.setattr(settings, f"apple_fm_host_{name}", value)
    judged = await requirements.judge(requirements.card_of(ALIAS, None, "system"), None)
    assert not judged.native and [check.code for check in judged.checks] == [*codes, "window_waits"]


@pytest.mark.parametrize(
    ("macos", "chip", "may"),
    [
        ("27.2", "Apple M2", True),
        ("27.10", "Apple M4 Max", True),
        ("27.1", "Apple M2", False),
        ("26.4", "Apple M4 Max", False),
        ("27.2", "Apple M1", False),
        ("27.2", "Apple A18 Pro", False),
        ("", "Apple M2", False),
        ("27.2", "", False),
        ("27.2 beta", "Apple M2", False),
        ("27.2", "M2Pro", False),
    ],
)
def test_only_a_mac_whose_version_and_chip_pass_may_be_measured(macos, chip, may):
    card = requirements.card_of(ALIAS, None, "system")
    assert requirements.may_measure(macos, chip) is may
    for outcome in ("at_least", "smaller"):
        assert (requirements.to_store(card, macos, chip, requirements.Measurement(outcome)) is not None) is may
    assert requirements.to_store(card, macos, chip, requirements.Measurement("unmeasurable", "why")) is None


def test_every_code_has_its_refusal_and_its_line_on_the_card():
    """One list of codes in three places: the judgment, the response schema and the page. A code
    added to one and not the others is a line the card cannot show or a refusal that raises."""
    import re
    from typing import get_args

    from app.schemas.ai import AppleCheckOut

    schema = set(get_args(AppleCheckOut.model_fields["code"].annotation))
    passing = {"macos_ok", "chip_ok", "window_ok"}
    assert schema == set(requirements._WHAT_FAILED) | passing
    root = Path(__file__).resolve().parents[2] / "frontend" / "src" / "features" / "ai"
    listed = re.search(r"APPLE_CHECK_CODES = \[(.*?)\] as const", (root / "api.ts").read_text(), re.S).group(1)
    assert set(re.findall(r'"(\w+)"', listed)) == schema
    copy = (root / "appleRequirementsCopy.ts").read_text()
    for code in schema:
        assert copy.count(f"    {code}: ") == 2, f"{code} needs one line in English and one in German"
    # No refusal carries a value: the sentence is the same for every Mac that fails the same way.
    assert not any("{" in sentence for sentence in requirements._WHAT_FAILED.values())


@pytest.mark.parametrize(
    ("then", "now", "still_counts"),
    [
        ({}, {}, True),
        ({"macos": "27.3"}, {"macos": "27.3.1"}, True),  # A patch update keeps the measurement.
        ({"macos": "27.2"}, {"macos": "27.3"}, False),  # A minor update does not.
        ({"macos": "27.9"}, {"macos": "28.0"}, False),
        ({}, {"chip": "Apple M3"}, False),
        ({}, {"base_url": "http://127.0.0.1:1977/v1"}, False),
        ({}, {"model": "pcc"}, False),
        ({"base_url": ALIAS}, {"base_url": ALIAS, "host_reach": "custom"}, False),
    ],
)
def test_a_measurement_counts_only_for_what_it_was_taken_against(real_apple_requirements, then, now, still_counts):
    def bound(changes):
        mac = {"base_url": LOCAL, "host_reach": None, "model": "system", "macos": "27.2", "chip": "Apple M2"} | then | changes
        card = requirements.card_of(mac["base_url"], mac["host_reach"], mac["model"])
        return card, mac["macos"], mac["chip"]

    stored = _stored(*bound({}))
    check = requirements.stored_window(stored, requirements.binding(*bound(now)))
    assert check.code == ("window_ok" if still_counts else "window_not_measured")
    assert check.measured_at == (stored["measured_at"] if still_counts else None)


@pytest.mark.parametrize(
    ("statement", "counts"),
    [
        ({}, True),
        ({"endpoint": ALIAS + "/"}, True),
        ({"endpoint": "http://host.docker.internal:1977/v1"}, False),  # A statement about another endpoint.
        ({"endpoint": ""}, False),
        ({"reach": "custom"}, False),  # The same address reached another way presents another Host.
    ],
)
async def test_a_statement_counts_only_for_the_endpoint_it_names(monkeypatch, real_apple_requirements, statement, counts):
    monkeypatch.setattr(host_detect.platform, "system", lambda: "Linux")
    stated = {"endpoint": ALIAS, "reach": "docker_desktop", "version": "27.2", "chip": "M2 Pro"} | statement
    for name, value in stated.items():
        monkeypatch.setattr(settings, f"apple_fm_host_{name}", value)
    facts = await requirements.host_facts(requirements.card_of(ALIAS, None, "system"))
    assert facts == ((False, "27.2", "M2 Pro") if counts else (False, "", ""))


async def test_a_mac_that_runs_fm_serve_itself_is_read_and_its_statements_are_ignored(monkeypatch, real_apple_requirements):
    for name, value in (("endpoint", LOCAL), ("version", "27.3"), ("chip", "Apple M4")):
        monkeypatch.setattr(settings, f"apple_fm_host_{name}", value)
    judged = await _judged_as_read(monkeypatch, macos="27.1", chip="Apple M1")
    assert (judged.native, judged.macos.code, judged.chip.code) == (True, "macos_too_old", "chip_too_old")


async def _judged_as_read(monkeypatch, *, macos, chip):
    monkeypatch.setattr(host_detect.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(host_detect.platform, "mac_ver", lambda: (macos, ("", "", ""), "arm64"))
    monkeypatch.setattr(host_detect, "_chip", chip)
    return await requirements.judge(requirements.card_of(LOCAL, None, "system"), None)


async def test_every_test_gets_a_stand_in_mac_that_meets_all_three(apple_stand_in):
    """The stand-in is on unless a test asks otherwise: no version, no chip and no measurement were
    given here, and the judgment still passes."""
    assert apple_stand_in is True
    judged = await requirements.judge(requirements.card_of("https://nowhere.invalid/v1", None, "system"), None)
    assert judged.met and (judged.macos.value, judged.chip.value) == ("27.2", "Apple M2")


async def test_the_stand_in_steps_aside_when_a_test_asks_for_the_real_judgment(
    monkeypatch, apple_stand_in, real_apple_requirements
):
    assert apple_stand_in is False
    monkeypatch.setattr(host_detect.platform, "system", lambda: "Linux")
    judged = await requirements.judge(requirements.card_of("https://nowhere.invalid/v1", None, "system"), None)
    assert [check.code for check in judged.checks] == ["macos_not_stated", "chip_not_stated", "window_waits"]


def test_the_refusal_names_the_card_as_settings_does():
    from app.ai.providers import Provider
    from app.api.ai import CARD_LABELS

    assert f"the {CARD_LABELS[Provider.apple_fm]} card" in requirements._REFUSAL


# --- the documents say what the code holds ------------------------------------------------


@pytest.mark.parametrize("document", ["README.md", "docs/macos-app.md", "docs/releases/v1.8.0.md", "docs/ai-layer.md"])
def test_the_documents_state_the_three_requirements_as_the_code_holds_them(document):
    text = " ".join((Path(__file__).resolve().parents[2] / document).read_text().split())
    assert f"macOS {requirements.MIN_MACOS[0]}.{requirements.MIN_MACOS[1]} or later" in text
    assert f"M{requirements.MIN_CHIP_GENERATION} or newer" in text
    assert f"{requirements.MIN_WINDOW_TOKENS:,} tokens" in text


def test_the_summary_reason_is_listed_in_its_document_as_the_worker_logs_it():
    from app.summaries.diagnostics import REASONS

    listed = (Path(__file__).resolve().parents[2] / "docs" / "inventory-summaries.md").read_text()
    assert f"| `apple_requirements_unmet` | {REASONS['apple_requirements_unmet']} |" in listed

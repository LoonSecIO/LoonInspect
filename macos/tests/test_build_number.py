"""Hold the order of the Mac app's build number, CFBundleVersion.

Sparkle orders releases by this number, not by the version a person reads, and its installer
refuses to put a lower one over a higher one (#1074). macos/scripts/build-number.sh forms it,
and these checks hold that it increases with every published build: across a patch, a minor
and a major, across the candidates of one version, and across a rerun of one workflow run.

Run with python3 macos/tests/test_build_number.py. It runs the script and reads two files; it
needs bash, and no network, credentials or macOS tool.
"""

import re
import subprocess
import unittest
from pathlib import Path

MACOS = Path(__file__).resolve().parents[1]
SCRIPT = MACOS / "scripts/build-number.sh"


def build_number(version, run=None):
    """What build-app.sh stamps for this version: run is the workflow's BUILD_NUMBER, or None off the workflow."""
    arguments = [version] if run is None else [version, run]
    return subprocess.run(["bash", str(SCRIPT), *arguments], check=False, capture_output=True, text=True, timeout=10)


def number(version, run=None):
    result = build_number(version, run)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def sparkle_key(value):
    """The order Sparkle's standard comparator gives a number made only of integers and periods.

    SUStandardVersionComparator splits on the periods, compares each integer as a 64-bit number,
    and reads a missing trailing part as 0 (so 1.5 equals 1.5.0). Anything but digits and periods
    is refused here, since the comparator treats letters and dashes differently.
    """
    assert re.fullmatch(r"[0-9]+(\.[0-9]+)*", value), f"not integers and periods: {value!r}"
    parts = [int(part) for part in value.split(".")]
    assert all(part < 2**63 for part in parts), f"an integer in {value!r} does not fit Sparkle's 64 bits"
    return tuple(parts + [0] * (4 - len(parts)))


class BuildNumberTests(unittest.TestCase):
    def assertIncreases(self, numbers):
        for earlier, later in zip(numbers, numbers[1:]):
            self.assertLess(sparkle_key(earlier), sparkle_key(later), f"{later} must sort above {earlier}")

    def test_form_is_the_version_then_the_workflow_run_and_attempt(self):
        self.assertEqual(number("1.6.0", "72.1"), "10600.72.1")
        self.assertEqual(number("1.5.1", "71.2"), "10501.71.2")
        self.assertEqual(number("2.0.0", "1.1"), "20000.1.1")
        self.assertEqual(number("12.34.56", "7890.12"), "123456.7890.12")

    def test_order_holds_across_a_patch_a_minor_a_major_and_a_rerun(self):
        self.assertIncreases([
            number("1.6.0", "72.1"),   # a release
            number("1.6.0", "72.2"),   # the same run, run again
            number("1.6.0", "72.10"),  # attempts are numbers: 10 is after 9, not before 2
            number("1.6.1", "73.1"),   # a patch
            number("1.6.9", "74.1"),
            number("1.6.10", "75.1"),  # 10 is after 9 in the patch too
            number("1.7.0", "76.1"),   # a minor
            number("1.99.99", "77.1"),
            number("2.0.0", "78.1"),   # a major
        ])

    def test_order_holds_across_the_candidates_of_one_version(self):
        # rc.1, rc.2 and the release are one version built by three workflow runs.
        self.assertIncreases([number("1.6.0", "72.1"), number("1.6.0", "75.1"), number("1.6.0", "99.3"), number("1.6.0", "100.1")])

    def test_the_version_decides_before_the_run_number(self):
        # A patch to an older line, built later, stays below the newer line: 1.6.0 is never offered 1.5.2.
        self.assertIncreases([number("1.5.1", "71.1"), number("1.5.2", "900.1"), number("1.6.0", "72.1")])

    def test_every_build_sorts_above_the_builds_published_under_the_old_form(self):
        # Through 1.5.1 a workflow build was stamped <run number>.<attempt> alone.
        self.assertIncreases(["65.1", "71.2", number("1.5.2", "1.1")])

    def test_a_build_off_the_workflow_sorts_below_every_workflow_build_of_its_version(self):
        local = number("1.6.0")
        self.assertRegex(local, r"^10600\.0\.20[0-9]{10}$")  # 0 where the run number goes, then the UTC minute
        self.assertIncreases([number("1.5.99", "999999.99"), local, number("1.6.0", "1.1")])
        self.assertRegex(number("1.6.0", ""), r"^10600\.0\.20[0-9]{10}$")  # an empty BUILD_NUMBER is an unset one

    def test_refusals_say_what_to_correct_and_print_no_number(self):
        cases = [
            (("1.6",), "the app version is '1.6'"),
            (("v1.6.0", "72.1"), "the app version is 'v1.6.0'"),
            (("1.06.0", "72.1"), "the app version is '1.06.0'"),
            (("1.100.0", "72.1"), "has a minor or patch above 99"),
            (("1.6.100", "72.1"), "has a minor or patch above 99"),
            (("0.0.0", "72.1"), "starts with 0"),
            (("1.6.0", "42"), "BUILD_NUMBER is '42', and it must be <run number>.<attempt>"),
            (("1.6.0", "0.1"), "BUILD_NUMBER is '0.1'"),
            (("1.6.0", "72.0"), "BUILD_NUMBER is '72.0'"),
            (("1.6.0", "072.1"), "BUILD_NUMBER is '072.1'"),
            (("1.6.0", "72.1.3"), "BUILD_NUMBER is '72.1.3'"),
            (("1.6.0", "72.x"), "BUILD_NUMBER is '72.x'"),
            ((), "usage: build-number.sh"),
        ]
        for arguments, sentence in cases:
            with self.subTest(arguments=arguments):
                result = subprocess.run(["bash", str(SCRIPT), *arguments], check=False, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr.startswith("build-number: "), result.stderr)
                self.assertIn(sentence, result.stderr)

    def test_the_build_and_the_workflow_agree_on_who_forms_it(self):
        build = (MACOS / "scripts/build-app.sh").read_text()
        # One number, formed in one place, for CFBundleVersion, build_info.json and build-manifest.json.
        self.assertIn('build_number=$("$macos/scripts/build-number.sh" "$version" "${BUILD_NUMBER:-}")', build)
        self.assertEqual(build.count("build_number="), 1)
        self.assertNotIn("date -u +%Y%m%d.%H%M", build)
        for reader in ['plutil -replace CFBundleVersion -string "$build_number"', '"$version" "$build_number" <<', '"build": "$build_number"']:
            self.assertIn(reader, build)
        # The workflow passes the two integers the script expects, and nothing else.
        workflow = (MACOS.parent / ".github/workflows/macos-release.yml").read_text()
        passed = [line.strip() for line in workflow.splitlines() if "BUILD_NUMBER" in line]
        self.assertEqual(passed, ["BUILD_NUMBER: ${{ github.run_number }}.${{ github.run_attempt }}"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

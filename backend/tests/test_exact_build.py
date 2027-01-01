"""Which long version string a Mac's app is known by, and when it is known by none."""

import pytest

from app.mdm.addigy.contract import _application
from app.mdm.jamf.client import normalize_computer
from app.mdm.service import _by_build, apply_hashes
from app.schemas.payload import NormalizedApp


def _read(**app) -> NormalizedApp:
    record = {"id": "1", "general": {"name": "mac"}, "applications": [{"name": "App.app", "bundleId": "com.x"} | app]}
    return normalize_computer(record, ("general", "applications")).apps[0]


@pytest.mark.parametrize(
    ("version", "short", "long", "expected"),
    [
        ("4.87", "4.87", "4.87.26121439", "4.87.26121439"),
        ("1.20.0", "1.20.0", "6755", "6755"),
        ("3.0", "3.0", "3.0", "3.0"),
        ("4.87", None, None, None),  # Jamf Pro before 11.31 sends neither.
        ("6755", None, "6755", None),  # No short string: `version` may be the long one.
        ("4.87.26121439", "4.87", "4.87.26121439", None),  # `version` is the long one, and its own row answers it.
        ("4.87", "4.87", "", None),
        ("4.87", "4.87", "  ", None),
        ("4.87", "4.87", "9" * 64, "9" * 64),
        ("4.87", "4.87", "9" * 65, None),  # Cut to fit the column, it would name another build.
    ],
)
def test_the_long_string_is_kept_only_where_the_record_gives_both(version, short, long, expected) -> None:
    app = _read(version=version, cfBundleShortVersionString=short, cfBundleVersion=long)
    assert (app.version, app.short_version, app.bundle_version) == (version, None, expected)


def test_an_addigy_mac_is_read_the_same_way() -> None:
    both = _read(**_application({"name": "App", "identifier": "com.x", "version": "6755", "short_version": "1.20.0"}))
    assert (both.version, both.bundle_version) == ("1.20.0", "6755")
    one = _read(**_application({"name": "App", "identifier": "com.x", "version": "6755"}))
    assert (one.version, one.bundle_version) == ("6755", None)


def _copies(*longs: str | None) -> list[NormalizedApp]:
    return [apply_hashes(NormalizedApp(name="App.app", bundle_id="com.x", version="1.0", bundle_version=long)) for long in longs]


@pytest.mark.parametrize("longs", [("100", "200"), ("200", "100"), ("100", None), (None, "100"), ("100", "200", "200")])
def test_two_builds_of_one_version_on_a_mac_are_neither_build(longs) -> None:
    """They share one row. Either build's answer on it would be a claim about the other, a clean one included."""
    (held,) = _by_build(_copies(*longs)).values()
    assert (held.version, held.bundle_version, held.key_exact) == ("1.0", None, None)


def test_two_copies_of_one_build_are_that_build() -> None:
    (held,) = _by_build(_copies("100", "100")).values()
    assert held.bundle_version == "100" and held.key_exact is not None

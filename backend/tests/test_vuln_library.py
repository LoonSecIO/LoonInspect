"""The corpus epoch, from the wire to the seam (#248). Pure; no database, no network.

The library arrives as one published epoch — a signed link on the daily exchange, a
bundle, a manifest that digests every object in it. This suite drives the committed
fixture epoch (`tests/fixtures/epochs/0001/`, copied from LoonVD-Internal PR #12) through
the loader and asserts the four things the ruling is made of:

* **it is verified whole, or it is refused whole.** A tampered object, a manifest that is
  not the one the pointer signed, a member outside the epoch's directory, a row carrying
  an id in a namespace nothing mints — each is a named refusal, and each leaves the
  previous epoch answering;
* **the verdict comes from rows alone** (ruling R-D). A build with no row reads `None` —
  `unknown_app`, dated, never zero — even when the epoch compiled its title, because
  `titles.jsonl` is coverage metadata and one `key_title` is shared by many Jamf titles;
* **what it does not read, it does not refuse.** An epoch that grew a fourth object
  imports, and the object is counted and named rather than passed over in silence;
* **the aggregates are the corpus's, not this container's.** The row carries a capped id
  list beside uncapped counts, so `vuln_block` reports what was counted rather than
  recounting a list the cap already bit — and the block it produces is byte-identical to
  the one the finding-by-finding path produces for the same numbers.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import socket
import tarfile
import tracemalloc
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core import egress, vuln_library
from app.core.content_keys import app_full_key, app_title_key
from app.core.egress import BlockedCorpusUrl, validate_corpus_url
from app.core.vuln import NO_CORPUS, AssessedBuild, VulnCorpus, VulnFinding, loaded_corpus, vuln_block
from app.core.vuln_library import (
    MANIFEST_NAME,
    ROWS_NAME,
    TITLES_NAME,
    CorpusRefused,
    LibraryCorpus,
    VulnLibrary,
    corpus_pointer,
    download_bundle,
    download_signed,
    read_bundle,
)
from tests.test_vuln_block import LOOSE_IDS

EPOCH = Path(__file__).parent / "fixtures" / "epochs" / "0001"
BUNDLE = (EPOCH / "epoch-0001.tar.gz").read_bytes()
POINTER = json.loads((EPOCH / "current.json").read_text())
SIGNATURE = POINTER["signature"]

# The four identities the fixture is built from, keyed with THIS repository's frozen
# `content_keys` — the assertion that matters most in the file, because two
# implementations of one hash do not fail loudly when they drift; they answer
# `unknown_app` for an app the corpus knows perfectly well.
WIRESHARK_TITLE = app_title_key("Wireshark.app", "org.wireshark.Wireshark")
WIRESHARK_BUILD = app_full_key("Wireshark.app", "org.wireshark.Wireshark", "4.2.0", None)
CLEAN_BUILD = app_full_key("LoonVD Fixture Clean.app", "io.loonsec.fixture.clean", "2.6.0", None)
CLEAN_TITLE = app_title_key("LoonVD Fixture Clean.app", "io.loonsec.fixture.clean")
STALE_TITLE = app_title_key("LoonVD Fixture Stale.app", "io.loonsec.fixture.stale")
STALE_UNASSESSED_BUILD = app_full_key("LoonVD Fixture Stale.app", "io.loonsec.fixture.stale", "3.2.0", None)
UNKNOWN_TITLE = app_title_key("LoonVD Fixture Unknown.app", "io.loonsec.fixture.unknown")
UNKNOWN_BUILD = app_full_key("LoonVD Fixture Unknown.app", "io.loonsec.fixture.unknown", "1.0.0", None)

CORPUS_URL = "https://corpus.example.com/epochs/epoch-0001.tar.gz?signature=deadbeef"
AS_OF = date(2026, 9, 10)


def _members(bundle: bytes = BUNDLE) -> dict[str, bytes]:
    with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:gz") as tar:
        return {member.name.split("/")[-1]: tar.extractfile(member).read() for member in tar.getmembers()}


def _bundle(members: dict[str, bytes], *, top: str = "0001") -> bytes:
    """A bundle carrying exactly these members, under one top-level directory. The loader
    is what the test is about, so the writer here is deliberately dumb: it does not
    recompute a digest or a count."""
    return _raw_bundle({f"{top}/{name}": payload for name, payload in members.items()})


def _raw_bundle(paths: dict[str, bytes]) -> bytes:
    """A bundle whose member paths are written verbatim — the only way to hand the loader
    the paths a hostile publisher would."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, payload in paths.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def _rewritten(
    *,
    rows: list[dict] | None = None,
    titles: list[dict] | None = None,
    manifest: dict | None = None,
    raw_objects: dict[str, bytes] | None = None,
    extra: dict[str, bytes] | None = None,
    objects_extra: dict[str, dict] | None = None,
) -> tuple[bytes, str]:
    """A well-formed bundle with these objects, its manifest digests and counts corrected,
    and the signature a pointer would carry for it. The way an epoch that is *valid* but
    says something this container refuses gets built.

    `raw_objects` replaces a known object's stored bytes without re-encoding them (the way
    to hand the loader an object that is not text at all); `extra` adds members the format
    does not name today, described in the manifest as a publisher would describe them;
    `objects_extra` describes one in the manifest without shipping it."""
    members = _members()
    if rows is not None:
        members[ROWS_NAME] = gzip.compress(b"".join(json.dumps(row).encode() + b"\n" for row in rows), mtime=0)
    if titles is not None:
        members[TITLES_NAME] = gzip.compress(b"".join(json.dumps(title).encode() + b"\n" for title in titles), mtime=0)
    members.update(raw_objects or {})
    members.update(extra or {})
    described = json.loads(members[MANIFEST_NAME])
    for name in (ROWS_NAME, TITLES_NAME, *(extra or {})):
        payload = members[name]
        described["objects"][name] = {
            "sha256": hashlib.sha256(payload).hexdigest(),
            "bytes": len(payload),
            # Counted on bytes, not on text: an object under test may deliberately not be
            # UTF-8, and the manifest still has to describe it correctly.
            "rows": len(gzip.decompress(payload).split(b"\n")) - 1,
        }
    described["objects"].update(objects_extra or {})
    described.update(manifest or {})
    members[MANIFEST_NAME] = json.dumps(described, indent=2).encode()
    return _bundle(members), hashlib.sha256(members[MANIFEST_NAME]).hexdigest()


def _row(**overrides) -> dict:
    row = {
        "key_full": "v1:" + "a" * 64,
        "ids": ["CVE-2026-1000"],
        "truncated": False,
        "counts": {"total": 1, "kev": 0, "critical": 0, "high": 1, "medium": 0, "low": 0},
        "oldest_published": {
            "total": "2026-01-01T00:00:00Z",
            "critical": None,
            "high": "2026-01-01T00:00:00Z",
            "medium": None,
            "low": None,
        },
    }
    row.update(overrides)
    return row


def _title(**overrides) -> dict:
    title = {"title_id": "612", "key_title": "v1:" + "a" * 64, "catalog_last_modified": "2026-09-09T04:11:00Z"}
    return {**title, "versions_compiled": 1, **overrides}


def _library() -> VulnLibrary:
    epoch = read_bundle(BUNDLE, signature=SIGNATURE)
    return VulnLibrary(
        epoch_id=epoch.epoch_id,
        signature=epoch.signature,
        as_of=epoch.asof.date(),
        asof_at=epoch.asof,
        loaded_at=datetime.now(UTC),
        rows=epoch.rows,
        titles=epoch.titles,
    )


# --- the fixture epoch, read whole ------------------------------------------------------


def test_the_published_epoch_loads_and_is_what_it_says_it_is() -> None:
    """The happy path, end to end over the real artifact: the bundle's manifest is the one
    the pointer signed, every object matches its digest and its row count, and the epoch
    dates itself. `asof` is where `corpusAsOf` comes from, which is why it is asserted as a
    date rather than trusted."""
    epoch = read_bundle(BUNDLE, signature=SIGNATURE)
    assert epoch.epoch_id == "0001"
    assert epoch.asof == datetime(2026, 9, 10, 20, 0, 0, tzinfo=UTC)
    assert epoch.asof.date() == date(2026, 9, 10)
    assert len(epoch.rows) == 3
    # Four title lines for three applications: Jamf publishes one patch title per version
    # line, so `5F6` ("Wireshark 4.2") and `612` ("Wireshark") both name Wireshark.app and
    # both carry one `key_title`. Keyed on `title_id`, which is what they differ in.
    assert len(epoch.titles) == 4
    assert {coverage.key_title for coverage in epoch.titles.values()} == {
        WIRESHARK_TITLE,
        STALE_TITLE,
        CLEAN_TITLE,
    }
    # The manifest in the bundle is byte-identical to the published loose one — the
    # property that makes the bundle a transport rather than a second source of truth.
    assert _members()[MANIFEST_NAME] == (EPOCH / MANIFEST_NAME).read_bytes()


def test_the_wireshark_row_is_keyed_the_way_this_container_keys_an_installed_build() -> None:
    """The join is a string comparison between two hashes computed in two repositories,
    and nothing announces it when they stop agreeing — the answer just becomes
    `unknown_app` for an app the corpus knows. So the fixture's key is asserted against
    this repository's own `content_keys`, with `short_version=None` in the fourth slot
    (docs/vulnerabilities.md §4f)."""
    epoch = read_bundle(BUNDLE, signature=SIGNATURE)
    assert WIRESHARK_BUILD == "v1:c63d39b2960e648daa2def3aaa786e60f36e40f056947be5a31ec6b1171afd42"
    row = epoch.rows[WIRESHARK_BUILD]
    assert row.total == 17
    assert row.kev == 0
    assert row.severity == {"critical": 0, "high": 9, "medium": 8, "low": 0}
    assert row.oldest_published == date(2024, 1, 3)
    assert row.oldest_published_severity["medium"] == date(2024, 5, 14)
    assert row.oldest_published_severity["critical"] is None
    assert row.truncated is False
    assert len(row.ids) == 17
    assert row.ids[0] == "CVE-2025-1492"
    assert epoch.titles["5F6"].catalog_last_modified == "2025-10-09T08:24:33Z"


def test_assessed_and_clean_is_a_row_and_never_an_absent_one() -> None:
    """The format's load-bearing sentence, and §4f's one layer down: a build with no
    findings ships as a row with no ids. If clean and never-looked-at were both "no row",
    the honest answer for both would be `unknown_app` and a clean bill could never be
    given at all."""
    epoch = read_bundle(BUNDLE, signature=SIGNATURE)
    clean = epoch.rows[CLEAN_BUILD]
    assert clean.total == 0
    assert clean.ids == ()
    assert clean.oldest_published is None
    assert all(value is None for value in clean.oldest_published_severity.values())


# --- refusals: whole, or not at all -----------------------------------------------------


def test_a_tampered_object_is_refused_and_names_the_object() -> None:
    """The digest is over the object exactly as stored. A rows file swapped for another
    one — a truncated download, a substituted epoch — fails against the manifest that
    describes it, and nothing is imported."""
    members = _members()
    members[ROWS_NAME] = gzip.compress(b'{"key_full":"v1:00"}\n', mtime=0)
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(_bundle(members), signature=SIGNATURE)
    assert refused.value.state == "digest_mismatch"
    assert ROWS_NAME in str(refused.value)
    assert "still answers from the epoch it had" in str(refused.value)


def test_a_manifest_that_is_not_the_one_the_pointer_signed_is_refused() -> None:
    """Equality against the signature, in the one direction that matters: this is the
    epoch the exchange named, or it is not imported. The check is what makes a link that
    was replayed, cached or substituted detectable at all."""
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(BUNDLE, signature="0" * 64)
    assert refused.value.state == "signature_mismatch"


@pytest.mark.parametrize(
    "path",
    [
        "../escape.json",
        "0001/../../escape.json",
        "/etc/passwd",
        "manifest.json",  # no top-level directory at all
        "0002/manifest.json",  # a second top-level directory
    ],
)
def test_a_member_the_format_does_not_license_is_refused_before_it_is_read(path: str) -> None:
    """The bundle arrives over a link and `tarfile` writes wherever a member says.
    Nothing is ever extracted to disk here — the members are read in memory — and the
    format's own rule is enforced anyway, because a bundle that breaks it is not one this
    container should be reading at all."""
    paths = {f"0001/{name}": payload for name, payload in _members().items()}
    paths[path] = b"{}"
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(_raw_bundle(paths), signature=SIGNATURE)
    assert refused.value.state == "bundle_malformed"


def test_an_epoch_that_grew_a_fourth_object_imports_and_the_extra_one_is_named() -> None:
    """The additive-only clause, where it bites first. The community `verdicts` object this
    channel is promised is exactly a fourth entry, and a reader that refused it would freeze
    every deployed container at its last three-object epoch the day it shipped — containers
    in the field cannot be updated in lockstep, which is the contract's own opening.

    So an unknown member is read past and an unknown manifest entry is passed over — and
    **counted and named**, because a corpus that quietly grew an object nobody reads is a
    fact an operator should be able to see."""
    bundle, signature = _rewritten(extra={"verdicts.jsonl.gz": gzip.compress(b'{"key_full":"v1:00"}\n', mtime=0)})
    epoch = read_bundle(bundle, signature=signature)

    assert len(epoch.rows) == 3, "the objects this container reads are unaffected"
    assert len(epoch.titles) == 4
    assert epoch.ignored == ("verdicts.jsonl.gz",)


def test_an_unknown_object_in_the_manifest_alone_is_also_named() -> None:
    """The manifest is where a grown object is announced; the bundle is where it arrives.
    Either half on its own is still something this container passed over."""
    bundle, signature = _rewritten(objects_extra={"verdicts.jsonl.gz": {"sha256": "0" * 64, "bytes": 1, "rows": 1}})
    assert read_bundle(bundle, signature=signature).ignored == ("verdicts.jsonl.gz",)


def test_a_bundle_missing_an_object_is_refused() -> None:
    members = _members()
    del members[TITLES_NAME]
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(_bundle(members), signature=SIGNATURE)
    assert refused.value.state == "bundle_malformed"
    assert TITLES_NAME in str(refused.value)


def test_a_format_this_container_does_not_know_is_refused_and_says_what_to_do() -> None:
    """`epoch/2` is a new format, not an edit to this one. A consumer refuses it and never
    guesses — and the sentence names the fix an operator can actually take."""
    bundle, signature = _rewritten(manifest={"format": "epoch/2"})
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(bundle, signature=signature)
    assert refused.value.state == "epoch_malformed"
    assert "update the container" in str(refused.value)


@pytest.mark.parametrize(
    ("overrides", "because"),
    [
        ({"ids": ["LOCAL-2026-000042"]}, "the reserved namespace nothing we ship mints"),
        ({"ids": ["GHSA-xxxx-yyyy-zzzz"]}, "a fourth namespace the wire never licensed"),
        ({"truncated": True}, "truncated with nothing dropped"),
        (
            {"counts": {"total": 1, "kev": 0, "critical": 1, "high": 0, "medium": 0, "low": 0}},
            "a band counted with no date to age it by",
        ),
        ({"oldest_published": {"total": None, "critical": None, "high": None, "medium": None, "low": None}}, "a date short"),
    ],
)
def test_a_row_the_wire_would_refuse_at_enqueue_is_refused_at_import(overrides: dict, because: str) -> None:
    """§5's requirement on this session, in a test: build the findings when the corpus is
    loaded, not per lookup. Every one of these rows would raise inside `VulnEnrichment` at
    enqueue — which is the middle of a device sync, on whichever fleet happens to install
    that app. Refused here instead, once, with the line named, and the previous epoch
    keeps answering."""
    bundle, signature = _rewritten(rows=[_row(**overrides)])
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(bundle, signature=signature)
    assert refused.value.state == "epoch_malformed", because
    assert "rows line 1" in str(refused.value)


@pytest.mark.parametrize("finding_id", LOOSE_IDS)
def test_an_id_in_other_digits_or_with_a_newline_after_it_refuses_the_epoch(finding_id: str) -> None:
    """#684, at the import §5 has the validator guard. The row is otherwise whole — one id, a
    total of one — so the id is the only thing refused: the epoch whole, as `epoch_malformed`,
    in the sentence a fourth namespace's row gets, with only the id in it changed."""
    fourth, refusals = "GHSA-xxxx-yyyy-zzzz", {}
    for value in (fourth, finding_id):
        bundle, signature = _rewritten(rows=[_row(ids=[value])])
        with pytest.raises(CorpusRefused) as refused:
            read_bundle(bundle, signature=signature)
        assert refused.value.state == "epoch_malformed"
        refusals[value] = str(refused.value)
    assert refusals[finding_id].startswith(f"epoch 0001's rows line 1 was refused: {finding_id!r} is not one of")
    assert refusals[finding_id] == refusals[fourth].replace(repr(fourth), repr(finding_id))


def test_an_object_that_matches_its_digest_and_is_not_text_is_a_named_refusal() -> None:
    """A digest is a claim about bytes and not about text. An object that hashes exactly as
    its manifest states and is nevertheless not UTF-8 used to leave a `UnicodeDecodeError`
    travelling out of the import, past `except CorpusRefused`, into the exchange tick's
    blanket handler — where the operator got `sharing exchange tick failed` and a stack
    trace instead of the named state §5 promises."""
    bundle, signature = _rewritten(raw_objects={TITLES_NAME: gzip.compress(b"\xff\xfe not text at all\n", mtime=0)})
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(bundle, signature=signature)
    assert refused.value.state == "object_not_utf8"
    assert TITLES_NAME in str(refused.value)
    assert "still answers from the epoch it had" in str(refused.value)


def test_titles_are_keyed_on_the_jamf_title_id_and_one_key_title_may_repeat() -> None:
    """Ruling R-D. Jamf publishes one patch title per version line, so sixteen of the
    catalog's seventeen Wireshark titles hash to one `key_title`; keyed on that, fifteen of
    them would vanish and one arbitrary stamp would answer for all sixteen. The fixture
    carries the repeat (`5F6` and `612`) rather than describing it."""
    epoch = read_bundle(BUNDLE, signature=SIGNATURE)
    wireshark = [coverage for coverage in epoch.titles.values() if coverage.key_title == WIRESHARK_TITLE]
    assert {coverage.title_id for coverage in wireshark} == {"5F6", "612"}
    assert len({coverage.catalog_last_modified for coverage in wireshark}) == 2, "two titles, two stamps, one key"


def test_a_titles_line_with_no_title_id_is_refused_because_nothing_could_key_it() -> None:
    bundle, signature = _rewritten(
        titles=[{"key_title": WIRESHARK_TITLE, "catalog_last_modified": "2026-09-09T04:11:00Z", "versions_compiled": 1}]
    )
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(bundle, signature=signature)
    assert refused.value.state == "epoch_malformed"
    assert "title_id" in str(refused.value)


def test_a_row_count_the_manifest_disagrees_with_is_refused() -> None:
    """The manifest counts lines after decompression, so a file that unpacks to fewer rows
    than it claims is a truncation the digest alone would not name."""
    bundle, _ = _rewritten(rows=[_row()])
    members = _members(bundle)
    described = json.loads(members[MANIFEST_NAME])
    described["objects"][ROWS_NAME]["rows"] = 99
    members[MANIFEST_NAME] = json.dumps(described, indent=2).encode()
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(_bundle(members), signature=hashlib.sha256(members[MANIFEST_NAME]).hexdigest())
    assert refused.value.state == "digest_mismatch"


# --- what a small bundle may unpack to ----------------------------------------------------

MIB = 1024 * 1024
ROW_LINE = json.dumps(_row()).encode() + b"\n"


def _refusal_and_peak(bundle: bytes, signature: str) -> tuple[CorpusRefused, float]:
    """How the loader refused this bundle, and the most MiB it held on the way there."""
    tracemalloc.start()
    try:
        with pytest.raises(CorpusRefused) as refused:
            read_bundle(bundle, signature=signature)
        return refused.value, tracemalloc.get_traced_memory()[1] / MIB
    finally:
        tracemalloc.stop()


def _member(name: str, size: int = 0, **pax: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(f"0001/{name}")
    info.size, info.pax_headers = size, pax
    return info


def _tar(*members: tarfile.TarInfo, kind: int = tarfile.PAX_FORMAT, shared: dict[str, str] | None = None) -> bytes:
    """A bundle written header for header, each member as many zeros as it says. `shared` is a
    pax header for the whole archive, which `tarfile` applies to every member after it."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=kind, pax_headers=shared) as tar:
        for info in members:
            tar.addfile(info, io.BytesIO(bytes(info.size)))
    return buffer.getvalue()


# 32 MiB that is all hole: nothing in the bundle backs the size it states.
_SPARSE = {"GNU.sparse.map": "0,0", "GNU.sparse.size": str(32 * MIB)}
_HEADERS = "65536 bytes to name its members"


@pytest.mark.parametrize(
    ("build", "because"),
    [
        (lambda: _tar(*(_member(f"extra-{n}", MIB) for n in range(30))), "past the 4194304-byte ceiling"),
        (lambda: _tar(_member(MANIFEST_NAME, 2 * MIB)), "is 2097152 bytes, past the 1048576-byte ceiling"),
        (lambda: _tar(_member(MANIFEST_NAME, **_SPARSE)), "as a sparse file"),
        (lambda: _tar(_member("extra", **_SPARSE)), "as a sparse file"),
        (lambda: _tar(_member("a/" + "b" * 3000)), "bbb…', and the format puts every member directly under one"),
        (lambda: _tar(*(_member(f"extra-{n}") for n in range(1000))), _HEADERS),
        (lambda: _tar(_member("a" * 2 * MIB), kind=tarfile.GNU_FORMAT), _HEADERS),
        (lambda: _tar(_member("a", comment="b" * 2 * MIB)), _HEADERS),
        (lambda: _tar(*(_member(f"{n}") for n in range(20)), shared={f"k{n}": "" for n in range(20_000)}), _HEADERS),
    ],
    ids=["members", "manifest", "sparse-known", "sparse-unknown", "path", "count", "long-name", "pax-record", "shared-header"],
)
def test_a_bundle_is_refused_before_it_unpacks_past_a_ceiling(build: Callable[[], bytes], because: str, monkeypatch) -> None:
    """None of these is the epoch its pointer names, and that is not known until the manifest is
    out of the tar: whatever unpacking costs is spent before the signature is compared. So the
    whole bundle has one ceiling, unknown members included, and its headers a smaller one."""
    monkeypatch.setattr(vuln_library, "_MAX_UNPACKED_BYTES", 4 * MIB)
    refused, peak = _refusal_and_peak(build(), "0" * 64)
    assert refused.state == "bundle_malformed" and because in str(refused), str(refused)
    assert peak < 12


@pytest.mark.parametrize(
    ("lines", "because"),
    [
        (ROW_LINE * 60_000, "decompresses past the 1048576-byte ceiling"),
        (b"\0" * 32 * MIB, "rows.jsonl.gz line 1 runs past the 1048576-byte ceiling"),
        (b"\n" * 4 * MIB, "holds more than 100000 lines"),
        (b"{}\n" * MIB, "rows line 1 carries no v1 content key"),
    ],
    ids=["object", "one-line", "blank-lines", "bad-rows"],
)
def test_an_object_is_read_a_line_at_a_time_and_refused_at_the_first_ceiling(lines: bytes, because: str, monkeypatch) -> None:
    """The manifest describes each of these correctly, so only the reading is left to refuse
    it. Nothing here is held whole: not the inflated object, and not the rows after a bad one."""
    if lines.startswith(ROW_LINE):
        monkeypatch.setattr(vuln_library, "_MAX_OBJECT_BYTES", MIB)
    refused, peak = _refusal_and_peak(*_rewritten(raw_objects={ROWS_NAME: gzip.compress(lines, mtime=0)}))
    assert refused.state == "epoch_malformed" and because in str(refused), str(refused)
    assert peak < 6


def test_the_ceilings_on_what_is_kept_refuse_one_past_and_not_one_at(monkeypatch) -> None:
    """The fixture is four titles, and three rows naming seventeen ids. What is kept is held again
    at every start, so an epoch past either count is refused at import, where one line says so.
    A published row is about 1.6 KB: an object ceiling that `_MAX_ROWS` of those do not fit under
    would hold every container in the field at an older epoch. Raising a ceiling raises what the
    worst epoch costs a container, so the number is changed here as well."""
    limits = (vuln_library._MAX_UNPACKED_BYTES, vuln_library._MAX_OBJECT_BYTES, vuln_library._MAX_ROWS, vuln_library._MAX_IDS)
    assert limits == (64 * MIB, 160 * MIB, 100_000, 2_000_000) and limits[2] * 1600 <= limits[1]
    longest = max(len(gzip.decompress(_members()[name])) for name in (ROWS_NAME, TITLES_NAME))
    monkeypatch.setattr(vuln_library, "_MAX_ROWS", 4)
    monkeypatch.setattr(vuln_library, "_MAX_IDS", 17)
    monkeypatch.setattr(vuln_library, "_MAX_OBJECT_BYTES", longest)
    assert len(read_bundle(BUNDLE, signature=SIGNATURE).rows) == 3

    for name, ceiling, because in (
        ("_MAX_IDS", 16, "rows name more than 16"),
        ("_MAX_ROWS", 2, "holds more than 2 lines"),
        ("_MAX_OBJECT_BYTES", longest - 1, "decompresses past"),
    ):
        monkeypatch.setattr(vuln_library, name, ceiling)
        with pytest.raises(CorpusRefused, match=because):
            read_bundle(BUNDLE, signature=SIGNATURE)


def test_a_second_gzip_stream_is_refused_and_zero_padding_is_not() -> None:
    """The publisher writes one stream an object. Joining more costs time that grows with the
    square of how many there are, on the event loop, so the second is named and not read,
    however much padding is put before it."""
    one = gzip.compress(ROW_LINE, mtime=0)
    doubled = _rewritten(raw_objects={ROWS_NAME: one + one})
    for bundle, signature in (doubled, (BUNDLE + BUNDLE, SIGNATURE), (BUNDLE + bytes(64 * 1024) + BUNDLE, SIGNATURE)):
        with pytest.raises(CorpusRefused, match="more than one gzip stream"):
            read_bundle(bundle, signature=signature)
    assert len(read_bundle(BUNDLE + bytes(512), signature=SIGNATURE).rows) == 3


def _described_by(manifest: bytes, rows: bytes = b"") -> tuple[bytes, str]:
    members = {**_members(), ROWS_NAME: rows, MANIFEST_NAME: manifest}
    return _bundle(members), hashlib.sha256(manifest).hexdigest()


def _member_past_any_offset() -> tuple[bytes, str]:
    """A pax record that says the member is empty, before a header that says it is 2**70 bytes."""
    empty = gzip.decompress(_tar(_member("a", **{"GNU.sparse.realsize": "0"})))[:1024]
    return gzip.compress(empty + _member("a", 2**70).tobuf(tarfile.GNU_FORMAT)), SIGNATURE


def _damaged_object() -> tuple[bytes, str]:
    damaged = gzip.compress(ROW_LINE * 40, mtime=0)[:60] + b"\xff" * 20
    described = json.loads(_members()[MANIFEST_NAME])
    described["objects"][ROWS_NAME] = {"sha256": hashlib.sha256(damaged).hexdigest(), "bytes": 80, "rows": 40}
    return _described_by(json.dumps(described).encode(), damaged)


@pytest.mark.parametrize(
    ("damaged", "because"),
    [
        (lambda: (BUNDLE[: len(BUNDLE) // 2], SIGNATURE), "not a readable bundle: its gzip stream is cut short"),
        (lambda: (gzip.compress(gzip.decompress(BUNDLE)[:600]), SIGNATURE), "ends inside '0001/manifest.json'"),
        (_member_past_any_offset, "not a readable bundle: Python int too large"),
        (_damaged_object, "rows.jsonl.gz could not be decompressed: it is not gzip"),
        (lambda: _described_by(b'{"format": ' + b"[" * 100_000), "the corpus manifest is not JSON"),
        (lambda: _rewritten(raw_objects={ROWS_NAME: gzip.compress(b"[" * 100_000 + b"\n")}), "line 1 is not JSON"),
        (lambda: _rewritten(rows=[_row(counts={**_row()["counts"], "total": float("inf")})]), "rows line 1 was refused"),
    ],
    ids=["cut-short", "cut-tar", "huge-offset", "damaged-object", "deep-manifest", "deep-row", "infinite-count"],
)
def test_damage_of_any_kind_is_a_named_refusal(damaged: Callable[[], tuple[bytes, str]], because: str) -> None:
    """`load_epoch_if_new` promises never to raise into the exchange, and catches `CorpusRefused`
    alone. Anything else the unpacking raises reaches the operator as a stack trace under
    "sharing exchange tick failed", or as Send now failing, instead of a line §5 walks."""
    bundle, signature = damaged()
    with pytest.raises(CorpusRefused, match=because):
        read_bundle(bundle, signature=signature)


def _counting(**counts: float) -> dict:
    """A row with a finding under each of its six counts, and those said here changed."""
    stated = {**dict.fromkeys(_row()["counts"], 1), **counts}
    dated = dict.fromkeys(_row()["oldest_published"], "2026-01-01T00:00:00Z")
    return _row(counts=stated, oldest_published=dated, truncated=stated["total"] > 1)


_WIDE = "\U0001f600" * 64
_NOT_A_DIGEST = ("a" * 63, "a" * 65, "a" * 63 + "A", _WIDE)
_NOT_TITLE_TEXT = [(name, text) for name in ("title_id", "catalog_last_modified") for text in ("a" * 65, _WIDE, "a\0")]
_TOO_MANY = [(name, count) for name in _row()["counts"] for count in (2**31, 1e308)]


@pytest.mark.parametrize(
    ("lines", "because"),
    [
        ([{"rows": [_row(key_full=f"v1:{key}")]} for key in _NOT_A_DIGEST], "rows line 1 carries no v1 content key"),
        ([{"titles": [_title(key_title=f"v1:{key}")]} for key in _NOT_A_DIGEST], "titles line 1 carries no v1 content key"),
        ([{"titles": [_title(**{name: text})]} for name, text in _NOT_TITLE_TEXT], "is not 64 or fewer plain ASCII"),
        ([{"titles": [_title(versions_compiled=count)]} for count in (-1, 2**31)], "titles line 1 is not the shape"),
        ([{"rows": [_counting(**{name: count})]} for name, count in _TOO_MANY], "refused: it carries a count past 2147483647"),
    ],
    ids=["row-key", "title-key", "title-text", "title-count", "row-count"],
)
def test_a_value_wider_than_the_format_is_refused(lines: list[dict], because: str) -> None:
    """Every value here is held for as long as the epoch answers, and again at each start, and
    its width in the file does not say what it costs. One emoji makes Python store the whole
    string at four bytes a character; `1e308` is an integer of 164 bytes. A NUL, or a number
    past its column, would reach the database and fail there, under advice to check the disk."""
    for line in lines:
        bundle, signature = _rewritten(**line)
        with pytest.raises(CorpusRefused, match=because):
            read_bundle(bundle, signature=signature)


def test_a_count_as_large_as_its_column_is_kept() -> None:
    most = 2**31 - 1
    row = _counting(**dict.fromkeys(_row()["counts"], most))
    bundle, signature = _rewritten(rows=[row], titles=[_title(versions_compiled=most)])
    assert [kept.total for kept in read_bundle(bundle, signature=signature).rows.values()] == [most]


# --- the pointer ------------------------------------------------------------------------


def test_the_pointer_is_read_tolerantly_and_a_missing_one_is_not_an_error() -> None:
    """Every field of the exchange response is optional and a V0 collector answers none of
    them. "No corpus today" has to be ordinary."""
    assert corpus_pointer(None) is None
    assert corpus_pointer({}) is None
    assert corpus_pointer({"signature": SIGNATURE}) is None
    assert corpus_pointer({"signature": SIGNATURE, "asof": "2026-09-10T20:00:00Z", "url": CORPUS_URL}) is not None
    assert corpus_pointer({"signature": "not-a-digest", "asof": "2026-09-10T20:00:00Z", "url": CORPUS_URL}) is None


def test_a_pointer_without_asof_still_loads_because_the_manifest_dates_the_epoch() -> None:
    """`asof` rides on the pointer as a convenience for a server answering a link from one
    object read; the manifest is the authority and is what `read_bundle` dates the epoch
    from. It was added to the pointer after the first pointers were written, so refusing
    an epoch over a field this container never consults would buy a silent `off` for
    nothing."""
    pointer = corpus_pointer({"signature": SIGNATURE, "url": CORPUS_URL})
    assert pointer is not None and pointer.asof is None
    unparseable = corpus_pointer({"signature": SIGNATURE, "asof": "the tenth", "url": CORPUS_URL})
    assert unparseable is not None and unparseable.asof is None
    assert read_bundle(BUNDLE, signature=pointer.signature).asof == datetime(2026, 9, 10, 20, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("corpus", "names"),
    [
        ("not-a-mapping", "an object"),
        ({"url": CORPUS_URL}, "no signature"),
        ({"signature": "not-a-digest", "url": CORPUS_URL}, "not a sha256"),
        ({"signature": SIGNATURE}, "no link"),
    ],
)
def test_a_pointer_that_cannot_be_used_says_why_rather_than_going_quiet(corpus: object, names: str, caplog) -> None:
    """A `corpus` key the server sent and this container could not use is a fourth way to
    reach a silent `off`, and silence there looks exactly like an epoch that never moved.
    Every drop names its reason (docs/diagnosability.md rule 3); an ABSENT key stays silent,
    because "nothing today" is the ordinary answer and not a fault."""
    with caplog.at_level("WARNING"):
        assert corpus_pointer(corpus) is None
    assert names in caplog.text
    assert "assessment: off" in caplog.text
    caplog.clear()
    with caplog.at_level("WARNING"):
        assert corpus_pointer(None) is None
    assert caplog.text == ""


def test_a_corpus_link_this_container_will_not_dial_is_not_a_pointer(caplog) -> None:
    """The response names a destination and this container fetches it, which makes it the
    third egress sink (#131's two are `base_url` and a destination). A refusal is loud —
    the operator should be able to find "we declined the link" rather than a silence that
    looks like an epoch that never moved."""
    for url in ("http://corpus.example.com/e.tar.gz", "https://127.0.0.1/e.tar.gz", "https://169.254.169.254/e.tar.gz"):
        with caplog.at_level("WARNING"):
            assert corpus_pointer({"signature": SIGNATURE, "asof": "2026-09-10T20:00:00Z", "url": url}) is None
        assert "refuses" in caplog.text
        caplog.clear()
    assert validate_corpus_url(CORPUS_URL) == CORPUS_URL
    with pytest.raises(BlockedCorpusUrl):
        validate_corpus_url("https://user:pass@corpus.example.com/e.tar.gz")


# --- the download -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_bundle_is_fetched_over_the_exchanges_own_transport() -> None:
    """Injectable for the reason `post_exchange`'s is: the whole loader runs against the
    committed fixture with no network, which is also the only way to write down what
    happens to a download that fails."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=BUNDLE)

    data = await download_bundle(CORPUS_URL, transport=httpx.MockTransport(handler))
    assert data == BUNDLE
    assert seen == [CORPUS_URL]
    assert read_bundle(data, signature=SIGNATURE).epoch_id == "0001"


@pytest.mark.asyncio
async def test_a_download_that_fails_is_a_named_state_and_not_a_traceback() -> None:
    with pytest.raises(CorpusRefused) as refused:
        await download_bundle(CORPUS_URL, transport=httpx.MockTransport(lambda _: httpx.Response(403)))
    assert refused.value.state == "download_failed"


@pytest.mark.asyncio
async def test_a_redirect_is_followed_only_somewhere_this_container_would_have_dialled() -> None:
    """The hole an automatic `follow_redirects=True` leaves: the egress rules judge the
    link the exchange named, and a `302` then points the request wherever it likes. Every
    hop is validated like the first, so the metadata endpoint is refused on hop two the
    same way it is on hop one."""
    hops = {
        CORPUS_URL: httpx.Response(302, headers={"Location": "https://cdn.example.com/e.tar.gz"}),
        "https://cdn.example.com/e.tar.gz": httpx.Response(200, content=BUNDLE),
    }
    assert await download_bundle(CORPUS_URL, transport=httpx.MockTransport(lambda r: hops[str(r.url)])) == BUNDLE

    to_metadata = httpx.MockTransport(lambda _: httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/"}))
    with pytest.raises(CorpusRefused) as refused:
        await download_bundle(CORPUS_URL, transport=to_metadata)
    assert refused.value.state == "download_failed"
    assert "refuses" in str(refused.value)


class Resolver(dict):
    """The addresses this container's DNS gives, by name; `asked` is every name it was asked for."""

    def __call__(self, host: str, *_args, **_kwargs) -> list[tuple]:
        self.asked.append(host)
        if host not in self:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [(socket.AF_UNSPEC, socket.SOCK_STREAM, 6, "", (self[host], 0))]


@pytest.fixture
def dns(monkeypatch) -> Resolver:
    names = Resolver()
    names.asked = []
    monkeypatch.setattr(socket, "getaddrinfo", names)
    return names


def _never_dialled(request: httpx.Request) -> httpx.Response:  # pragma: no cover - the assertion is that it is not called
    raise AssertionError(f"dialled {request.url.host}")


NEVER = httpx.MockTransport(_never_dialled)


async def _refused_link(url: str, **how) -> str:
    with pytest.raises(CorpusRefused) as refused:
        await download_signed(url, what="corpus", max_bytes=99, **how)
    assert refused.value.state == "download_failed" and "X-Sig" not in str(refused.value)
    return str(refused.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("address", "kind"),
    [
        ("127.0.0.1", "a loopback address"),
        ("::1", "a loopback address"),
        ("169.254.169.254", "a link-local address"),
        ("64:ff9b::a9fe:a9fe", "a link-local address"),  # the same one, from a DNS64 resolver
        ("fd00:ec2::254", "a cloud service address"),
        ("fd20:ce::254", "a cloud service address"),
        ("fd00:c1::a9fe:a9fe", "a cloud service address"),
        ("fd00:a9fe:a9fe::1", "a cloud service address"),
        ("100.100.100.200", "a cloud service address"),
    ],
)
async def test_a_link_is_judged_by_where_its_name_goes_before_it_is_dialled(dns: Resolver, address: str, kind: str) -> None:
    """The rule a destination lives under, on the first hop and on every redirect: a name can
    pass the literal check and lead to this container itself. The refusal says what the DNS
    answered, because that is the thing an operator can look at."""
    dns.update({"store.example.com": "203.0.113.9", "inside.example.com": address})
    expected = f"somewhere this container refuses: the corpus link may not point at inside.example.com: it resolves to {address}"
    first = await _refused_link("https://inside.example.com/e?X-Sig=1", transport=NEVER, resolve=True)
    assert first.startswith(f"the corpus link points {expected}, which is {kind}")

    seen: list[str] = []

    def moved(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://inside.example.com/e?X-Sig=2"})

    then = await _refused_link("https://store.example.com/e?X-Sig=1", transport=httpx.MockTransport(moved), resolve=True)
    assert then.startswith(f"the corpus link redirected {expected}, which is {kind}")
    assert seen == ["store.example.com"]


@pytest.mark.asyncio
async def test_the_name_is_asked_about_whenever_the_download_is_a_real_one(dns: Resolver) -> None:
    """Off for a transport that is handed in, on for the one production uses. An address
    written as one number is a name to the literal check and an address to the resolver."""
    dns["2852039166"] = "169.254.169.254"
    assert "it resolves to 169.254.169.254" in await _refused_link("https://2852039166/e")
    ok = httpx.MockTransport(lambda _: httpx.Response(200, content=b"epoch"))
    assert await download_bundle(CORPUS_URL, transport=ok) == b"epoch"
    assert dns.asked == ["2852039166"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("host", "because"),
    [
        ("localhost.", "that is a loopback name"),
        ("127.0.0.1.", "that is a loopback address"),
        ("127\u30020\u30020\u30021", "that is a loopback address"),
        ("sub\uff0elocalhost", "that is a loopback name"),
        ("0177.0.0.1", "is not a URL this server can parse: check the host"),
        ("0177.0.0.1.", "is not a URL this server can parse: check the host"),
        (".", "must name a host"),
        ("...", "must name a host"),
    ],
)
@pytest.mark.parametrize("shared_rule_reads_spellings", [True, False])
async def test_a_link_is_judged_by_the_host_that_would_be_dialled(
    host: str, because: str, shared_rule_reads_spellings: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`urlsplit` reads each of these as some other name. httpx reads the first four as this
    container and `0177.0.0.1` as no address at all; without its last dot `0177.0.0.1.` is the
    same, and the dots name no host. Refused with no resolver to ask, and by the download's own
    reading even where the shared rule has none."""
    if not shared_rule_reads_spellings:
        monkeypatch.setattr(egress, "_judged_host", lambda name: name)
    said = await _refused_link(f"https://{host}/e", transport=NEVER)
    assert said.startswith("the corpus link points somewhere this container refuses: the corpus link ") and because in said


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("host", "asked", "address"),
    [
        ("store.example.com", "store.example.com", "64:ff9b::5db8:d822"),  # IPv4 only, on a network with only IPv6
        ("store.example.com", "store.example.com", "10.0.5.20"),
        ("store.example.com.", "store.example.com.", "203.0.113.9"),
        ("stra\u00dfe.example", "xn--strae-oqa.example", "203.0.113.9"),
        ("store.example.com", "store.example.com", None),  # a resolver with no answer refuses nothing
    ],
    ids=["dns64", "private", "rooted", "idn", "no-answer"],
)
async def test_an_ordinary_store_still_answers(dns: Resolver, host: str, asked: str, address: str | None) -> None:
    """The name asked about is the one dialled, letter for letter and with its last dot: another
    spelling can have another answer."""
    if address:
        dns[asked] = address
    ok = httpx.MockTransport(lambda _: httpx.Response(200, content=b"epoch"))
    assert await download_signed(f"https://{host}/e", what="corpus", max_bytes=9, transport=ok, resolve=True) == b"epoch"
    assert dns.asked == [asked]


@pytest.mark.asyncio
async def test_the_ceiling_stops_the_download_rather_than_measuring_it_afterwards(monkeypatch) -> None:
    """A cap applied to `response.content` bounds what is *kept*, not what is *read*: a
    publisher answering with ten gigabytes would be refused only once ten gigabytes were in
    this container's memory. The body is therefore read in chunks and abandoned at the first
    one that crosses the line — which is what this asserts, by counting the chunks the
    transport actually got asked for."""
    monkeypatch.setattr(vuln_library, "_MAX_BUNDLE_BYTES", 32)
    served: list[int] = []

    async def endless():
        for index in range(64):
            served.append(index)
            yield b"x" * 8

    with pytest.raises(CorpusRefused) as refused:
        await download_bundle(CORPUS_URL, transport=httpx.MockTransport(lambda _: httpx.Response(200, content=endless())))

    assert refused.value.state == "download_failed"
    assert "ceiling" in str(refused.value)
    assert len(served) < 64, "the stream was abandoned, not drained"


@pytest.mark.asyncio
async def test_a_compressed_answer_is_counted_as_sent_and_never_inflated(monkeypatch) -> None:
    """httpx asks for gzip by default and inflates what comes back before `aiter_bytes` hands it
    over, so the ceiling counted a body that was already in memory. The download asks for
    `identity`, and what a server compresses anyway is counted, and passed on, as it was sent."""
    monkeypatch.setattr(vuln_library, "_MAX_BUNDLE_BYTES", MIB)
    sent, asked = gzip.compress(bytes(32 * MIB)), []

    async def body():
        yield sent

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.headers["accept-encoding"])
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=body())

    tracemalloc.start()
    try:
        assert await download_bundle(CORPUS_URL, transport=httpx.MockTransport(handler)) == sent
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert asked == ["identity"]
    assert peak < 2 * MIB, f"held {peak / MIB:.0f} MiB"


@pytest.mark.asyncio
async def test_the_download_is_let_go_before_its_rows_are_stored(monkeypatch) -> None:
    """Storing is when an import holds the most, and up to 64 MiB of download is no use to it."""
    held = []

    async def body():
        yield BUNDLE + bytes(32 * MIB)

    async def store(db, epoch):
        held.append(tracemalloc.get_traced_memory()[0] / MIB)
        raise CorpusRefused("epoch_malformed", "far enough")

    monkeypatch.setattr(vuln_library, "stored_signature", AsyncMock(return_value=None))
    monkeypatch.setattr(vuln_library, "store_epoch", store)
    served = httpx.MockTransport(lambda _: httpx.Response(200, content=body()))
    tracemalloc.start()
    try:
        await vuln_library.load_epoch_if_new(None, corpus_pointer({"signature": SIGNATURE, "url": CORPUS_URL}), transport=served)
    finally:
        tracemalloc.stop()
    assert len(held) == 1 and held[0] < 4, held


@pytest.mark.asyncio
@pytest.mark.parametrize("location", ["javascript:alert(1)", "mailto:someone@example.com"])
async def test_a_redirect_to_no_web_address_is_a_refusal_and_not_a_crash(location) -> None:
    """httpx refuses these itself, with an error that is not one of its HTTP errors: uncaught, it ended the whole exchange."""
    answer = httpx.MockTransport(lambda _: httpx.Response(302, headers={"Location": location}))
    with pytest.raises(CorpusRefused) as refused:
        await download_bundle(CORPUS_URL, transport=answer)
    assert refused.value.state == "download_failed" and "did not complete" in str(refused.value)
    assert location not in str(refused.value)


async def test_a_redirect_loop_ends_rather_than_spins() -> None:
    circular = httpx.MockTransport(lambda r: httpx.Response(302, headers={"Location": str(r.url)}))
    with pytest.raises(CorpusRefused) as refused:
        await download_bundle(CORPUS_URL, transport=circular)
    assert refused.value.state == "download_failed"
    assert "redirected more than" in str(refused.value)


def test_a_bundle_whose_directory_and_manifest_disagree_is_refused() -> None:
    """The epoch id names the directory. A bundle whose two halves disagree about which
    epoch it is has one of them wrong and no way to say which."""
    with pytest.raises(CorpusRefused) as refused:
        read_bundle(_bundle(_members(), top="0002"), signature=SIGNATURE)
    assert refused.value.state == "bundle_malformed"


# --- the seam ---------------------------------------------------------------------------


def test_the_library_corpus_satisfies_the_protocol_and_dates_itself() -> None:
    corpus = LibraryCorpus(_library())
    assert isinstance(corpus, VulnCorpus)
    assert corpus.as_of == date(2026, 9, 10)
    assert loaded_corpus() is NO_CORPUS, "nothing in this suite installs a library"


def test_a_rowless_build_of_a_known_title_is_unknown_app_and_never_a_clean_bill() -> None:
    """The trap §4f exists to name, and since ruling R-D there is no branch that escapes
    it: the epoch compiled this title, and that licenses nothing. A verdict comes from a
    row, so a build with no row reads `unknown_app` — dated, never zero, never `()` — and
    the coverage metadata beside it answers a different question entirely."""
    corpus = LibraryCorpus(_library())
    assert corpus.library.compiled_title("A17").key_title == STALE_TITLE
    assert corpus.findings(key_title=STALE_TITLE, key_full=STALE_UNASSESSED_BUILD) is None
    assert corpus.findings(key_title=UNKNOWN_TITLE, key_full=UNKNOWN_BUILD) is None
    block = vuln_block(corpus, key_title=STALE_TITLE, key_full=STALE_UNASSESSED_BUILD, as_of=AS_OF)
    assert block.assessment == "unknown_app"
    assert block.counts is None
    assert block.corpus_as_of == date(2026, 9, 10)


def test_a_rowed_build_is_covered_with_the_epochs_own_numbers() -> None:
    corpus = LibraryCorpus(_library())
    block = vuln_block(corpus, key_title=WIRESHARK_TITLE, key_full=WIRESHARK_BUILD, as_of=AS_OF)
    assert block.assessment == "covered"
    assert block.counts.total == 17
    assert block.counts.severity.high == 9
    assert block.days_oldest_published.total == (AS_OF - date(2024, 1, 3)).days
    assert block.days_oldest_published.severity.critical is None
    assert block.vuln_ids[0] == "CVE-2025-1492"
    assert block.vuln_ids_truncated is False


def test_a_clean_row_is_covered_with_zero_which_is_a_clean_bill() -> None:
    block = vuln_block(LibraryCorpus(_library()), key_title="v1:whatever", key_full=CLEAN_BUILD, as_of=AS_OF)
    assert block.assessment == "covered"
    assert block.counts.total == 0
    assert block.vuln_ids == []
    assert block.days_oldest_published.total is None


# --- precomputed aggregates versus the finding-by-finding path --------------------------


def test_precomputed_aggregates_and_derived_findings_produce_the_same_block() -> None:
    """The widening, proved rather than asserted: for the same findings, the block built
    from a stored row is identical to the block built from the findings themselves. The
    wire does not move — only where the counting happened does."""

    findings = [
        VulnFinding(id="CVE-2026-0001", published=date(2026, 1, 5), severity="critical", kev=True),
        VulnFinding(id="CVE-2026-0002", published=date(2025, 6, 1), severity="high"),
        VulnFinding(id="CVE-2026-0003", published=date(2024, 3, 3), severity=None),
    ]

    class _Derived:
        as_of = date(2026, 9, 10)

        def findings(self, *, key_title: str, key_full: str):
            return findings

    class _Precomputed:
        as_of = date(2026, 9, 10)

        def findings(self, *, key_title: str, key_full: str):
            return AssessedBuild(
                total=3,
                kev=1,
                severity={"critical": 1, "high": 1, "medium": 0, "low": 0},
                oldest_published=date(2024, 3, 3),
                oldest_published_severity={
                    "critical": date(2026, 1, 5),
                    "high": date(2025, 6, 1),
                    "medium": None,
                    "low": None,
                },
                ids=("CVE-2026-0001", "CVE-2026-0002", "CVE-2026-0003"),
            )

    keys = {"key_title": "v1:t", "key_full": "v1:f"}
    derived = vuln_block(_Derived(), as_of=AS_OF, **keys)
    precomputed = vuln_block(_Precomputed(), as_of=AS_OF, **keys)
    assert precomputed.model_dump(by_alias=True) == derived.model_dump(by_alias=True)
    # And the reason the widening was needed at all: the total the row states survives a
    # capped list, where recounting the list would report the cap instead of the truth.
    assert derived.counts.total == 3


def test_a_capped_list_never_shortens_the_count_and_says_the_cap_bit() -> None:
    """`counts.total` is the uncapped truth (§4e). A row that names fewer ids than it
    counts is the normal case for a busy build, and the flag is what keeps this
    container's own cap free to move."""

    class _Corpus:
        as_of = date(2026, 9, 10)

        def findings(self, *, key_title: str, key_full: str):
            return AssessedBuild(
                total=120,
                kev=0,
                severity={"critical": 0, "high": 120, "medium": 0, "low": 0},
                oldest_published=date(2024, 1, 1),
                oldest_published_severity={"critical": None, "high": date(2024, 1, 1), "medium": None, "low": None},
                ids=tuple(f"CVE-2026-{index:04d}" for index in range(1, 51)),
                truncated=True,
            )

    block = vuln_block(_Corpus(), key_title="v1:t", key_full="v1:f", as_of=AS_OF)
    assert block.counts.total == 120
    assert len(block.vuln_ids) == 50
    assert block.vuln_ids_truncated is True

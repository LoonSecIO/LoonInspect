"""LoonSec's patch-policy document, checked without a database (#614).

`tests/fixtures/patch_policy/reference.json` is a hand-made `patch_policy_reference` (schema 1)
that follows the plan's data contract: three apps (two with public timelines, one whose versions
are undated), a channel named beside Chrome's track and not walked (`other_channels`), every
exclusion reason, both CVE clocks, and fictional CVE ids (`CVE-2099-*`) so no number in it reads
as a fact about a real app. LoonVD's builder produces the real one; until then
this file is what the check is held to. Editing it means recomputing its `doc_id`, which the first
test here prints when it moves.

What needs a database — storing, keeping two copies, the state row, the tier gate and the
exchange end to end — is `test_patch_policy_feed_db.py`.
"""

from __future__ import annotations

import copy
import gzip
import json
import re
from pathlib import Path

import httpx
import pytest

from app.core import patch_policy_feed as feed
from app.core import patch_policy_timelines as timelines
from app.core.vuln_library import CorpusRefused, download_signed

FIXTURE = Path(__file__).parent / "fixtures" / "patch_policy" / "reference.json"
RAW = FIXTURE.read_bytes()
DOC = json.loads(RAW)
GZ = gzip.compress(RAW, mtime=0)
LINK = "https://patch-policy.example-bucket.s3.amazonaws.com/patch-policy/patch_walk/2/docs/x.json.gz?X-Amz-Signature=secret"

_ROOT = Path(__file__).resolve().parents[2]
_EN_TS = (_ROOT / "frontend" / "src" / "i18n" / "en.ts").read_text()
_RUNBOOK = (_ROOT / "docs" / "troubleshooting.md").read_text()


def _resigned(doc: dict) -> bytes:
    """A document with its `doc_id` recomputed: a change the check must judge on its merits,
    not one the digest refuses first."""
    doc = copy.deepcopy(doc)
    doc["doc_id"] = feed.canonical_doc_id(doc)
    return json.dumps(doc).encode()


def _refusal(data: bytes, **kwargs) -> str:
    with pytest.raises(feed.DocumentRefused) as refused:
        feed.read_document(data, **kwargs)
    return str(refused.value)


# --- the fixture is the contract it stands in for -------------------------------------------


def test_the_fixture_is_checked_whole_and_its_doc_id_is_its_contents() -> None:
    assert feed.canonical_doc_id(DOC) == DOC["doc_id"], f"recompute the fixture's doc_id: {feed.canonical_doc_id(DOC)}"
    doc = feed.read_document(GZ, expected_doc_id=DOC["doc_id"])
    assert (doc.doc_id, doc.schema, doc.algorithm) == (DOC["doc_id"], 1, "patch_walk/2")
    assert doc.as_of.isoformat() == "2026-11-23T20:00:00+00:00"
    # The bytes as they arrived are what is kept, and what `sha256` names.
    assert doc.body_gz == GZ
    assert [app["app"] for app in doc.body["apps"]] == ["chrome", "wireshark", "vlc"]


def test_a_document_that_arrives_as_plain_json_is_read_and_kept_compressed() -> None:
    """A file an operator decompressed is the same document: same doc_id, kept as gzip."""
    doc = feed.read_document(RAW)
    assert doc.doc_id == DOC["doc_id"]
    assert gzip.decompress(doc.body_gz) == RAW


def test_the_fixture_names_no_mdm_source_anywhere_the_builder_gate_looks() -> None:
    """The plan's build gate, held on the stand-in too: no key anywhere, and no string under
    `sources` or an app's `identity`, names Jamf or Fleet, and every identity basis is one the
    allowlist names. CPE values are exempt; this fixture has none that match either."""
    pattern = re.compile(r"jamf|fleet", re.I)

    def keys(value):
        if isinstance(value, dict):
            for key, inner in value.items():
                yield key
                yield from keys(inner)
        elif isinstance(value, list):
            for inner in value:
                yield from keys(inner)

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for inner in value.values():
                yield from strings(inner)
        elif isinstance(value, list):
            for inner in value:
                yield from strings(inner)

    assert not [key for key in keys(DOC) if pattern.search(key)]
    assert not [text for text in strings(DOC["sources"]) if pattern.search(text)]
    for app in DOC["apps"]:
        assert app["identity"]["basis"] in ("hand", "homebrew_cask")
        assert not [text for text in strings(app["identity"]) if pattern.search(text)]


# --- the check ----------------------------------------------------------------------------


def test_a_doc_id_that_is_not_what_the_body_hashes_to_is_refused() -> None:
    tampered = copy.deepcopy(DOC)
    tampered["apps"][0]["tracks"][0]["cves"][0]["published"] = "2025-10-01"
    said = _refusal(json.dumps(tampered).encode())
    assert said.startswith(f"its doc_id {DOC['doc_id'][:12]}… is not what its contents hash to")


def test_a_document_that_is_not_the_one_the_exchange_named_is_refused() -> None:
    said = _refusal(GZ, expected_doc_id="0" * 64)
    assert (
        said
        == f"it is not the document the exchange named: its doc_id is {DOC['doc_id'][:12]}… and the exchange named 000000000000…"
    )


@pytest.mark.parametrize(
    ("key", "value", "said"),
    [
        ("kind", "patch_policy_replay", 'its kind is "patch_policy_replay", not patch_policy_reference'),
        ("schema", 2, "its schema is 2; this build reads schema 1"),
        ("algorithm", "patch_walk/3", 'its algorithm is "patch_walk/3"; this build reads patch_walk/2'),
        ("algorithm", "patch_walk/1", 'its algorithm is "patch_walk/1"; this build reads patch_walk/2'),
    ],
)
def test_a_kind_schema_or_algorithm_this_build_does_not_read_is_refused_by_name(key, value, said) -> None:
    other = copy.deepcopy(DOC)
    other[key] = value
    assert _refusal(_resigned(other)) == said


def _track(doc: dict, app: str = "wireshark", index: int = 0) -> dict:
    return next(a for a in doc["apps"] if a["app"] == app)["tracks"][index]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda t: t["counts"].update(listed=5), "cves lists 2 ≠ counts.listed 5"),
        (lambda t: t["counts"].update(versions=3), "versions lists 4 ≠ counts.versions 3"),
        (lambda t: t["counts"].update(candidates=4), "counts.candidates 4 ≠ listed 2 + excluded 1 + not_detectable 0"),
        (lambda t: t["counts"]["clock"].update(published=0), "1 rows use the published clock ≠ counts.clock.published 0"),
        (lambda t: t["exclusions"]["by_reason"].update(rejected=1), "exclusions.by_reason sums to 2"),
        (lambda t: t["exclusions"]["by_reason"].pop("rejected"), "does not name exactly the document's exclusion_reasons"),
        (lambda t: t["not_detectable"].update(count=1), "not_detectable lists 0, says 1"),
        (lambda t: t["cves"][0].update(affected=[[0, 9]]), "has an affected run [0, 9] outside its 4 versions"),
        (lambda t: t["cves"][0].update(fixes=[{"line": "4.4", "index": 4}]), "has a fix index 4 outside its 4 versions"),
        (
            lambda t: t["cves"][0].update(fixes=[{"line": "4.4", "index": 3, "named": 4.4}]),
            "has a fix whose named version 4.4 is not text",
        ),
        (lambda t: t["cves"][1].update(clock="detectable_at"), "uses the detectable_at clock and has no detectable_at day"),
        (lambda t: t["exclusions"]["cves"][0].update(cve_id="CVE-2099-2001"), "a CVE is listed twice"),
        (lambda t: t["versions"][1].update(keys=["4.4.0"]), "a version key is listed twice"),
    ],
)
def test_counts_that_do_not_close_refuse_the_whole_document_naming_the_track(change, said) -> None:
    broken = copy.deepcopy(DOC)
    change(_track(broken))
    refused = _refusal(_resigned(broken))
    assert refused.startswith("its own counts disagree (wireshark wireshark/4.4: ")
    assert said in refused


def test_a_fix_naming_nvds_own_version_as_text_is_read() -> None:
    """`fixes[].named` (ruled 2026-11-25) is NVD's fix version where the index points at the next
    listed version at or above it, or is null because none qualifies. Text is read; anything else is
    refused above."""
    named = copy.deepcopy(DOC)
    _track(named)["cves"][0]["fixes"] = [
        {"line": "4.4", "index": 3, "named": "4.4.2.1"},
        {"line": "4.2", "index": None, "named": "4.2.9"},
    ]
    doc = feed.read_document(_resigned(named))
    assert _track(doc.body)["cves"][0]["fixes"][0]["named"] == "4.4.2.1"


def test_a_document_with_or_without_the_retired_reason_word_is_read() -> None:
    """`fixed_version_not_in_timeline` is no longer the walk's (ruled 2026-11-25), and LoonSec's data
    drops it. The fixture still lists it, in `exclusion_reasons` and in every track's `by_reason`; a
    document that drops it from both is read the same way. Dropping it from one and not the other is
    still a count that does not close."""
    word = "fixed_version_not_in_timeline"
    assert word in DOC["exclusion_reasons"]
    assert feed.read_document(GZ).doc_id == DOC["doc_id"]
    without = copy.deepcopy(DOC)
    without["exclusion_reasons"].remove(word)
    for app in without["apps"]:
        for track in app["tracks"]:
            assert track["exclusions"]["by_reason"].pop(word) == 0
    assert word not in feed.read_document(_resigned(without)).body["exclusion_reasons"]

    half = copy.deepcopy(without)
    _track(half)["exclusions"]["by_reason"][word] = 0
    assert "does not name exactly the document's exclusion_reasons" in _refusal(_resigned(half))


def test_a_track_naming_a_timeline_the_document_does_not_describe_is_refused() -> None:
    broken = copy.deepcopy(DOC)
    _track(broken)["timeline"] = "somewhere-else"
    assert _refusal(_resigned(broken)) == "it lacks sources.timelines.somewhere-else, which wireshark wireshark/4.4 names"


def test_an_app_with_two_default_tracks_is_refused() -> None:
    broken = copy.deepcopy(DOC)
    _track(broken, index=1)["default"] = True
    assert _refusal(_resigned(broken)) == "its own counts disagree (wireshark has 2 default tracks, not 1)"


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (b"\x1f\x8b not really gzip", "it is not a gzip file this container can read"),
        (GZ[:-12], "its gzip stream is cut short"),
        (b"<html>captive portal</html>", "it is not JSON (JSONDecodeError)"),
        (b"[]", "it is a JSON list, not an object"),
    ],
)
def test_bytes_that_are_not_a_document_are_refused_in_words(data, said) -> None:
    assert _refusal(data) == said


def test_a_document_that_decompresses_past_the_ceiling_is_stopped_there(monkeypatch) -> None:
    monkeypatch.setattr(feed, "_MAX_JSON_BYTES", 1024)
    assert _refusal(GZ) == "it decompresses past the 1024-byte ceiling this container accepts"


# --- the check is total: whatever the bytes, a document or a refusal in words ------------------


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda t: t.update(timeline=["wireshark-tags"]), "it lacks wireshark wireshark/4.4 timeline as text"),
        (lambda t: t.update(label={"en": "Wireshark 4.4"}), "it lacks wireshark wireshark/4.4 label as text"),
        (lambda t: t.update(channel=1), "it lacks wireshark wireshark/4.4 channel as text"),
        (lambda t: t.update(edition=False), "it lacks wireshark wireshark/4.4 edition as text"),
        (
            lambda t: t["exclusions"]["cves"][0].update(cve_id={"id": "CVE-2099-2003"}),
            "it lacks wireshark wireshark/4.4 exclusions.cves, each with a cve_id",
        ),
        (
            lambda t: t["not_detectable"].update(count=1, cves=[["CVE-2099-2009"]]),
            "it lacks wireshark wireshark/4.4 not_detectable.cves, each a CVE id",
        ),
        (
            # A row is not an id: the contract lists not_detectable as CVE ids, as the walk reads them.
            lambda t: t["not_detectable"].update(count=1, cves=[{"cve_id": "CVE-2099-2009", "published": "2025-10-15"}]),
            "it lacks wireshark wireshark/4.4 not_detectable.cves, each a CVE id",
        ),
        (
            lambda t: t.update(promotions=[{"major": "4", "date": "2024-08-28"}]),
            "it lacks wireshark wireshark/4.4 promotions as rows of {versions: [i, j], promoted: day}",
        ),
        (
            lambda t: t.update(
                promotions=[{"versions": [2, 3], "promoted": "2024-11-20"}, {"versions": [1, 1], "promoted": "2024-12-01"}]
            ),
            "it lacks wireshark wireshark/4.4 promotions as rows of {versions: [i, j], promoted: day}",
        ),
        (
            lambda t: t.update(promotions=[{"versions": [0, 4], "promoted": "2024-08-28"}]),
            "it lacks wireshark wireshark/4.4 promotions as rows of {versions: [i, j], promoted: day}",
        ),
    ],
)
def test_a_value_of_the_wrong_shape_is_refused_in_words_not_raised(change, said) -> None:
    """Each of these once raised a bare TypeError out of the check, or would have answered every
    `GET /api/patch-policy/apps` with a 500 after it was stored. The check runs at container
    startup when PATCH_POLICY_FEED_FILE is set, so a shape it cannot word must still be refused."""
    broken = copy.deepcopy(DOC)
    change(_track(broken))
    assert _refusal(_resigned(broken)).startswith(said)


def test_an_app_whose_bundle_ids_are_not_a_list_of_ids_is_refused() -> None:
    broken = copy.deepcopy(DOC)
    broken["apps"][0]["bundle_ids"] = 7
    assert _refusal(_resigned(broken)) == "it lacks chrome.bundle_ids as a list of bundle ids"


def test_the_fixture_names_a_channel_beside_its_tracks_and_a_document_without_one_is_read_too() -> None:
    """`other_channels` is additive: the fixture's Chrome names its extended stable channel, whose
    141.0.7390.108 is also on the stable track's list, and absent, null or empty is no channel."""
    (extended,) = DOC["apps"][0]["other_channels"]
    assert (extended["channel"], extended["versions"]) == ("extended", ["140.0.7339.207", "140.0.7339.213", "141.0.7390.108"])
    stable_keys = {key for version in DOC["apps"][0]["tracks"][0]["versions"] for key in version["keys"]}
    assert "141.0.7390.108" in stable_keys
    for value in ("absent", None, []):
        other = copy.deepcopy(DOC)
        if value == "absent":
            del other["apps"][0]["other_channels"]
        else:
            other["apps"][0]["other_channels"] = value
        assert feed.read_document(_resigned(other)).body["apps"][0].get("other_channels", "absent") == value


_CHANNEL = {"channel": "extended", "label": "Google Chrome (extended stable)", "source": "https://example.test/x", "versions": []}


@pytest.mark.parametrize(
    ("value", "said"),
    [
        (
            "extended",
            "it lacks chrome.other_channels as a list of channels, each with channel, label and source as text and "
            "versions as a list of versions",
        ),
        (
            [["extended"]],
            "it lacks chrome.other_channels as a list of channels, each with channel, label and source as text and "
            "versions as a list of versions",
        ),
        ([{**_CHANNEL, "channel": None}], "it lacks chrome.other_channels[0].channel as text"),
        ([{**_CHANNEL, "channel": " "}], "it lacks chrome.other_channels[0].channel as text"),
        ([{**_CHANNEL, "label": {"en": "Extended"}}], "it lacks chrome.other_channels[0].label as text"),
        ([_CHANNEL, {**_CHANNEL, "source": 7}], "it lacks chrome.other_channels[1].source as text"),
        ([{key: v for key, v in _CHANNEL.items() if key != "versions"}], "it lacks chrome.other_channels[0].versions"),
        ([{**_CHANNEL, "versions": "140.0.7339.207"}], "it lacks chrome.other_channels[0].versions as a list of versions"),
        ([{**_CHANNEL, "versions": ["140.0.7339.207", 141]}], "it lacks chrome.other_channels[0].versions as a list"),
        ([{**_CHANNEL, "versions": [""]}], "it lacks chrome.other_channels[0].versions as a list of versions"),
        ([_CHANNEL, _CHANNEL], "its own counts disagree (chrome.other_channels lists extended twice)"),
        (
            [{**_CHANNEL, "versions": ["140.0.7339.207", "140.0.7339.207"]}],
            "its own counts disagree (chrome.other_channels[0]: a version is listed twice)",
        ),
        # The contract's spelling: a version spelled otherwise would match nothing an instance reads.
        *(
            (
                [{**_CHANNEL, "versions": ["140.0.7339.207", version]}],
                "it lacks chrome.other_channels[0].versions spelled as an instance reads them (lowercase, no space "
                f"around, Mozilla's esr suffix stripped): {json.dumps(version)} is not",
            )
            for version in ("128.5.1esr", "128.1.0ESR", "140.0.7339.213B", " 140.0.7339.213", "140.0.7339.213\t")
        ),
        (
            [_CHANNEL, {**_CHANNEL, "channel": "EXTENDED"}],
            "its own counts disagree (chrome.other_channels lists EXTENDED twice)",
        ),
        *(
            (
                [{**_CHANNEL, "channel": walked}],
                f"its own counts disagree (chrome.other_channels[0] names {walked}, a channel a track of chrome walks)",
            )
            for walked in ("stable", "Stable")
        ),
        *(
            (
                [{**_CHANNEL, "source": source}],
                "it lacks chrome.other_channels[0].source as the https URL its versions were read from",
            )
            for source in ("javascript:alert(1)", "http://example.test/x", "not a url", "https://")
        ),
    ],
)
def test_a_malformed_other_channels_is_refused_in_words(value, said) -> None:
    """The channels a day-walk sets aside are held to their shape like everything else the route
    reads: a document whose `other_channels` is not that shape is refused naming where, and the
    copy already held keeps answering."""
    broken = copy.deepcopy(DOC)
    broken["apps"][0]["other_channels"] = value
    assert _refusal(_resigned(broken)).startswith(said)


def test_other_channels_versions_in_any_order_and_a_number_two_channels_share_are_read() -> None:
    """Order is not held: LoonSec lists a channel's versions in its own version order (Firefox ESR's
    91.5.0 before 102.0), and an instance matches by membership. Two channels may share a number;
    a timeline's version is the first listed channel's, as `split` documents."""
    other = copy.deepcopy(DOC)
    other["apps"][0]["other_channels"] = [
        {**_CHANNEL, "versions": ["140.0.7339.213", "140.0.7339.207", "91.5.0"]},
        {**_CHANNEL, "channel": "beta", "label": "Google Chrome (beta)", "versions": ["140.0.7339.213"]},
    ]
    assert len(feed.read_document(_resigned(other)).body["apps"][0]["other_channels"]) == 2


def test_json_nested_past_the_parsers_depth_is_refused_in_words() -> None:
    deep = b"[" * 200_000 + b"]" * 200_000
    assert _refusal(deep) == "it is not JSON this container reads (it nests more deeply than any document does)"
    assert _refusal(gzip.compress(deep, mtime=0)).startswith("it is not JSON this container reads")


def test_anything_else_the_check_trips_over_is_a_refusal_naming_the_exception(monkeypatch) -> None:
    """The net under the worded checks: a defect in the check itself is still `invalid`, the copy
    held keeps answering, and the bracket names what to report (§32, state AB)."""

    def trips(_body):
        raise TypeError("a shape nobody worded")

    monkeypatch.setattr(feed, "_first_problem", trips)
    assert _refusal(GZ) == "its structure could not be checked (TypeError)"


def test_a_row_with_a_detectable_day_must_say_it_uses_that_clock() -> None:
    """The rule (detectable_at where known, NVD publication as the fallback) is checked, not
    trusted: the day-walk places a row by whether it carries detectable_at, so a row saying
    otherwise would be counted one way on the API and walked another."""
    broken = copy.deepcopy(DOC)
    newest = _track(broken, index=1)
    row = next(r for r in newest["cves"] if r["cve_id"] == "CVE-2099-2004")
    row["clock"] = "published"
    newest["counts"]["clock"] = {"detectable_at": 1, "published": 2}
    assert _refusal(_resigned(broken)) == (
        "its own counts disagree (wireshark wireshark/newest: CVE-2099-2004 has a detectable_at day and says it uses "
        "the published clock)"
    )


# Catalogs as an instance holds them before either was ever read: no Jamf title synced, and the
# Fleet catalog flag off.
_NO_JAMF = timelines.JamfCatalog(size=0, refreshed_at=None, titles=())
_FLEET_OFF = timelines.FleetHistory(
    enabled=False,
    catalog_read=False,
    checked_ok_at=None,
    catalog_detail=None,
    history_failure=None,
    titles=(),
    snapshot="unread",
    snapshot_detail=None,
    answered_at=None,
)


async def test_every_document_the_check_accepts_is_one_the_route_can_serve() -> None:
    """What `read_document` stores, `GET /api/patch-policy/apps` answers with on every load until
    LoonSec publishes another: its response model is held to the fixture here."""
    from app.core import patch_policy_views as views
    from app.schemas.patch_policy import PatchPolicyAppOut

    body = feed.read_document(GZ).body
    sources = await views.sources_of(body, _NO_JAMF, _FLEET_OFF)
    for app in feed.app_summaries(body):
        PatchPolicyAppOut.model_validate({**app, "sources": sources[app["app"]]})


@pytest.mark.asyncio
async def test_the_feed_file_read_never_raises_even_when_every_write_fails(monkeypatch, tmp_path) -> None:
    """`load_feed_file` runs in the container's startup. A malformed file whose state row cannot
    be written either — by a failure that is not the database's own error type — still answers,
    and the file is marked seen so the next tick does not repeat it."""
    from app.core.config import settings

    path = tmp_path / "patch-policy.json"
    path.write_bytes(b"[" * 200_000 + b"]" * 200_000)
    monkeypatch.setattr(settings, "patch_policy_feed_file", str(path))
    monkeypatch.setattr(feed, "_file_seen", None)

    async def nothing_held(_db):
        return None

    class _Broken:
        async def execute(self, *_args, **_kwargs):
            raise AssertionError("every write fails")

        async def commit(self) -> None:
            pass

        async def rollback(self) -> None:
            pass

    monkeypatch.setattr(feed, "current_doc", nothing_held)
    assert await feed.load_feed_file(_Broken()) is None
    assert feed._file_seen is not None and feed._file_seen[0] == str(path)


@pytest.mark.asyncio
async def test_startup_survives_a_feed_file_reader_that_raises(monkeypatch) -> None:
    """The lifespan and the exchange tick call the file read through one guard: a defect in it is
    a logged line beginning `patch-policy data`, never a container that will not start.

    The logger is stood in for rather than read through caplog: importing `app.main` installs the
    process's own log handler, which would replace caplog's when this test is the first to import it."""
    from app import main

    async def raises(_db):
        raise RuntimeError("a defect")

    logged: list[str] = []

    class _Logger:
        def exception(self, message: str, *args: object) -> None:
            logged.append(message % args if args else message)

    monkeypatch.setattr(main, "load_patch_policy_feed_file", raises)
    monkeypatch.setattr(main, "logger", _Logger())
    await main.read_patch_policy_feed_file(object())
    assert len(logged) == 1
    assert logged[0].startswith("patch-policy data not read from PATCH_POLICY_FEED_FILE: an unexpected failure, not a refusal")


# --- the pointer the exchange carries --------------------------------------------------------


def test_the_pointer_is_read_tolerantly_and_says_which_of_four_things_it_is() -> None:
    assert feed.read_offer(None).kind == "not_published"
    assert feed.read_offer({}).kind == "not_published"

    newer = feed.read_offer({"patch_walk/3": {"signature": "a" * 64, "asof": "2026-11-23T20:00:00Z", "url": LINK}})
    assert (newer.kind, newer.algorithms) == ("algorithm_unknown", ("patch_walk/3",))
    # patch_walk/1 is never published (ruled 2026-11-27), and is not this build's to download either.
    older = feed.read_offer({"patch_walk/1": {"signature": "a" * 64, "asof": "2026-11-23T20:00:00Z", "url": LINK}})
    assert (older.kind, older.algorithms) == ("algorithm_unknown", ("patch_walk/1",))

    offer = feed.read_offer({"patch_walk/2": {"signature": DOC["doc_id"], "asof": "2026-11-23T20:00:00Z", "url": LINK}})
    assert offer.kind == "pointer" and offer.pointer.signature == DOC["doc_id"] and offer.pointer.url == LINK
    # The signed link is a credential: never in a repr, so never in a log line by accident.
    assert "secret" not in repr(offer)

    for broken, said in (
        ([], "the exchange's patch_policy field is a list, not an object"),
        ({"patch_walk/2": {"url": LINK}}, "the exchange's patch_walk/2 entry carries no sha256 signature"),
        ({"patch_walk/2": {"signature": "a" * 64}}, "the exchange's patch_walk/2 entry carries no link"),
    ):
        unusable = feed.read_offer(broken)
        assert (unusable.kind, unusable.detail) == ("unusable", said)

    refused = feed.read_offer({"patch_walk/2": {"signature": "a" * 64, "url": "http://169.254.169.254/latest/"}})
    assert refused.kind == "unusable" and refused.host == "169.254.169.254"
    assert refused.detail.startswith("the exchange named a link this container refuses (the patch-policy link must be")


def test_the_entry_may_say_when_loonsecs_publisher_last_built_and_absence_is_not_known() -> None:
    """`built_at` is additive (2026-11-24): an entry that carries it says when LoonSec's publisher
    last finished a build, changed or not, which only names why a stale copy is old (the copy's own
    `as_of` decides stale, the next test); one without it, or with something that is not an instant
    with a zone, leaves that unknown, and is still a link."""
    from datetime import UTC, datetime

    def entry(**extra) -> feed.Offer:
        return feed.read_offer(
            {"patch_walk/2": {"signature": DOC["doc_id"], "asof": "2026-11-23T20:00:00Z", "url": LINK, **extra}}
        )

    assert entry(built_at="2026-11-24T07:12:03Z").pointer.built_at == datetime(2026, 11, 24, 7, 12, 3, tzinfo=UTC)
    assert entry(built_at="2026-11-24T08:12:03+01:00").pointer.built_at == datetime(2026, 11, 24, 7, 12, 3, tzinfo=UTC)
    for unknown in ({}, {"built_at": None}, {"built_at": "yesterday"}, {"built_at": "2026-11-24T07:12:03"}, {"built_at": 3}):
        offer = entry(**unknown)
        assert offer.kind == "pointer" and offer.pointer.built_at is None, unknown


def test_stale_is_judged_from_the_copys_own_date_and_a_fresh_build_never_makes_it_current() -> None:
    """LoonSec's exchange contract (2026-11-25): an instance judges a copy's age from `as_of`, the
    NVD state it was built from, and reads `built_at` only for the cause. A publisher that finishes
    a build every night over NVD data that has not advanced writes no new document, so `built_at`
    stays fresh over old data: that copy is stale, and judging from `built_at` would call it current."""
    from datetime import UTC, datetime, timedelta

    as_of = datetime(2026, 11, 20, 6, tzinfo=UTC)
    now = as_of + timedelta(days=4)
    # A build finished an hour ago over a 4-day-old NVD state: stale, and the publisher is running.
    assert feed.held_freshness(as_of, now - timedelta(hours=1), now) == ("stale", True)
    # The publisher's last build is itself more than three days old: stale, and it has stopped.
    assert feed.held_freshness(as_of, as_of + timedelta(hours=1), now) == ("stale", False)
    # Not said (an older LoonSec, or the file): the copy's own date.
    assert feed.held_freshness(as_of, None, now) == ("stale", False)
    # Three days to the second is not more than three days; a minute past is.
    assert feed.held_freshness(as_of, None, as_of + feed.STALE_AFTER) == ("current", False)
    assert feed.held_freshness(as_of, None, as_of + feed.STALE_AFTER + timedelta(minutes=1)) == ("stale", False)
    # A young copy is current whatever the build says.
    assert feed.held_freshness(now - timedelta(days=1), now - timedelta(hours=1), now) == ("current", True)
    assert feed.held_freshness(now - timedelta(days=1), None, now) == ("current", False)


def test_stale_says_why_the_copy_is_old() -> None:
    """Three causes, each with its own words: the publisher running over NVD data that has not
    advanced, the publisher stopped, and (no `built_at`) only the copy's own date. The page's
    template opens every one the same way (`en.ts`), and §32 step 7 walks each cause."""
    from datetime import date

    unknown = feed.sentence_for("stale", as_of=date(2026, 11, 20))
    assert unknown == "Showing patch-policy data dated 2026-11-20, more than three days old; the walk ends 2026-11-19."
    running = feed.sentence_for("stale", as_of=date(2026, 11, 20), built_at=date(2026, 11, 24), publisher_running=True)
    assert running == (
        "Showing patch-policy data dated 2026-11-20, more than three days old: LoonSec's publisher last ran on 2026-11-24, "
        "but its NVD data has not advanced since 2026-11-20, and the walk ends 2026-11-19."
    )
    stopped = feed.sentence_for("stale", as_of=date(2026, 11, 20), built_at=date(2026, 11, 20))
    assert stopped == (
        "Showing patch-policy data dated 2026-11-20, more than three days old: LoonSec's publisher last ran on 2026-11-20, "
        "more than three days ago, and the walk ends 2026-11-19."
    )
    for sentence in (unknown, running, stopped):
        assert sentence.split(" 2026-")[0] in _EN_TS
    # The page says each one word for word: its English templates, filled with the same values.
    page = {
        key: re.search(rf"\n {{8}}{key}: \([^)]*\) =>\s*`([^`]*)`", _EN_TS) for key in ("stale", "staleRunning", "staleStopped")
    }
    assert all(page.values()), f"en.ts has no template for {[key for key, found in page.items() if not found]}"
    filled = {
        key: found.group(1)
        .replace("${asOf}", "2026-11-20")
        .replace("${until}", "2026-11-19")
        .replace("${builtAt}", "2026-11-24" if key == "staleRunning" else "2026-11-20")
        for key, found in page.items()
    }
    assert filled == {"stale": unknown, "staleRunning": running, "staleStopped": stopped}
    step = re.sub(r"\s+", " ", _RUNBOOK.split('\n## 32. "', 1)[1].split("\n## 33. ", 1)[0]).replace("*", "")
    for cause in (
        "LoonSec's publisher last ran on …, but its NVD data has not advanced since",
        "LoonSec's publisher last ran on …, more than three days ago",
        "more than three days old; the walk ends",
    ):
        assert cause in step, f"§32 does not walk the cause {cause!r}"
    # The field that says which cause the instance judged is named where the causes are, and in AA's report.
    seven = step.split(" 7. Showing patch-policy data dated", 1)[1].split(" 8. An instance with no network", 1)[0]
    report = step.split(" AA. The exchange answers", 1)[1].split(" AB. ", 1)[0]
    assert "`feed.publisherRunning`" in seven and "`feed.publisherRunning`" in report


# --- the download it shares with the corpus ---------------------------------------------------


@pytest.mark.asyncio
async def test_the_patch_policy_download_says_patch_policy_and_keeps_the_status() -> None:
    """`download_signed` is the corpus's download, generalised: the same cap and per-hop redirect
    check, its own words, and the status the store answered with kept for the state row."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=GZ)

    data = await download_signed(LINK, what="patch-policy", max_bytes=1 << 20, transport=httpx.MockTransport(handler))
    assert data == GZ and "patch-policy" in seen[0].headers["user-agent"]

    with pytest.raises(CorpusRefused) as refused:
        await download_signed(
            LINK, what="patch-policy", max_bytes=1 << 20, transport=httpx.MockTransport(lambda _: httpx.Response(403))
        )
    assert str(refused.value) == "the patch-policy download did not complete (HTTP 403)"
    assert refused.value.http_status == 403 and "secret" not in str(refused.value)

    to_metadata = httpx.MockTransport(lambda _: httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/"}))
    with pytest.raises(CorpusRefused) as refused:
        await download_signed(LINK, what="patch-policy", max_bytes=1 << 20, transport=to_metadata)
    assert str(refused.value).startswith(
        "the patch-policy link redirected somewhere this container refuses: the patch-policy link must be"
    )

    with pytest.raises(CorpusRefused) as refused:
        await download_signed("https://localhost./p", what="patch-policy", max_bytes=16, transport=httpx.MockTransport(handler))
    assert str(refused.value).startswith(
        "the patch-policy link points somewhere this container refuses: the patch-policy link may not point at localhost"
    )
    assert len(seen) == 1

    with pytest.raises(CorpusRefused) as refused:
        await download_signed(LINK, what="patch-policy", max_bytes=16, transport=httpx.MockTransport(handler))
    assert str(refused.value).startswith("the patch-policy download passed the 16-byte ceiling")


# --- what an organization reads ---------------------------------------------------------------


def published_checks(doc: dict) -> dict:
    """The document as LoonVD publishes it: every track with public dates carries `check`, the walk
    of those dates at each window the walk does not refuse, and `doc_id` moves with it."""
    from app.core import patch_policy_walk as walk

    done = copy.deepcopy(doc)
    for app in done["apps"]:
        for track in app["tracks"]:
            if not track.get("timeline"):
                continue
            timeline = walk.public_timeline(done, app=app["app"], track=track["track"])
            track["check"] = {}
            for years in walk.WINDOW_YEARS:
                try:
                    result = walk.walk(done, app=app["app"], track=track["track"], timeline=timeline, years=years)
                except walk.WalkRefused:
                    continue
                track["check"][f"{years}y"] = {stop: walk.check_totals(result, stop) for stop in walk.POLICIES}
    done["doc_id"] = feed.canonical_doc_id(done)
    return done


async def test_each_app_says_which_sources_can_date_it() -> None:
    """Each source answers per track: whether a walk of it can be shown, the default two-year window
    it would cover, and otherwise the state word and sentence that say why not (§33). Parity comes
    first, as on the walk route: an app with nothing LoonSec's totals can check offers no source."""
    from app.core import fleet_catalog
    from app.core import patch_policy_views as views

    views.reset_for_tests()
    doc = published_checks(DOC)
    apps = {app["app"]: app for app in feed.app_summaries(doc)}
    assert [t["track"] for t in apps["wireshark"]["tracks"]] == ["wireshark/4.4", "wireshark/newest"]
    assert apps["wireshark"]["tracks"][1]["clock"] == {"detectable_at": 2, "published": 1}
    sources = await views.sources_of(doc, _NO_JAMF, _FLEET_OFF)
    chrome, wireshark, vlc = sources["chrome"], sources["wireshark"], sources["vlc"]

    public = chrome["public"]
    assert (public["available"], public["state"], public["first"], public["last"]) == (
        True,
        "available",
        "2025-09-30",
        "2025-10-28",
    )
    assert public["ids"] == ["chrome-mac-stable"] and public["matched"] == 4 and public["sentence"] is None
    # The first release, 2025-09-30, and the 60 days the 60-day stop waits.
    assert public["tracks"][0]["since"] == "2025-11-29" and public["tracks"][0]["until"] == "2026-11-22"
    assert wireshark["public"]["ids"] == ["wireshark-tags"]
    assert [t["since"] for t in wireshark["public"]["tracks"]] == ["2024-11-22", "2024-11-22"]
    for app in (chrome, wireshark):
        assert (app["jamf"]["available"], app["jamf"]["state"], app["jamf"]["sentence"]) == (
            False,
            "never_synced",
            timelines.JAMF_NEVER_SYNCED_SENTENCE,
        )
        assert (app["fleet"]["state"], app["fleet"]["sentence"]) == ("flag_off", fleet_catalog.FLAG_OFF)
    # Undated versions: LoonSec holds no public dates, so nothing of the app can be checked against
    # its totals, and no source is offered, Jamf's and Fleet's included, in the walk route's words.
    no_dates = (
        "LoonSec holds no public release dates for VLC media player yet, so no walk of VLC media player can be checked "
        "against the totals LoonSec publishes, and no view of it is shown from any source, Jamf and Fleet included"
    )
    for source in ("public", "jamf", "fleet"):
        assert (vlc[source]["available"], vlc[source]["state"]) == (False, "no_public_dates"), source
        assert vlc[source]["sentence"].startswith(no_dates), source

    # The fixture as it stands, with no published totals at all: every source of every app is refused.
    views.reset_for_tests()
    bare = await views.sources_of(DOC, _NO_JAMF, _FLEET_OFF)
    assert {(app, source["state"]) for app, held in bare.items() for source in held.values()} == {
        ("chrome", "unchecked"),
        ("wireshark", "unchecked"),
        ("vlc", "no_public_dates"),
    }
    assert not any(source["available"] for held in bare.values() for source in held.values())


@pytest.mark.parametrize("state", feed.FEED_STATES)
def test_every_state_has_its_sentence_on_the_page_and_its_step_in_the_runbook(state) -> None:
    """docs/diagnosability.md rule 4, held: each state's words are the backend's, the page's
    (`en.ts`) and §32's, and rewording one without the others fails here. What the three share is
    each sentence's opening, up to its first value or the end of its first sentence: the page
    holds the rest as templates, and the runbook quotes the opening and elides the rest."""
    from datetime import date

    sentence = feed.sentence_for(state, as_of=date(2026, 11, 23), source="exchange", host="store.example", detail="x")
    fixed = re.split(r"\b(?:2026-11-2\d|store\.example|patch_walk/\d+)\b|\(x\)|: x\.", sentence)[0]
    opening = fixed.split(". ")[0].strip().rstrip(".")
    assert len(opening) >= 15, f"{state}'s sentence starts with a value: {sentence!r}"
    assert opening in _EN_TS, f"the page does not say {state}'s sentence: {opening!r}"
    section = re.sub(r"\s+", " ", _RUNBOOK.split('\n## 32. "', 1)[1]).replace("*", "")
    if state != "current":  # an answer, not a path
        assert opening in section, f"§32 does not walk {state}: {opening!r}"


def test_the_feed_downloads_only_what_the_walk_reads() -> None:
    """One way of reading the data on both sides: the exchange's entry this build follows, and the
    document it stores, are the walk's algorithm (#953 moved both to `patch_walk/2`)."""
    from app.core import patch_policy_walk as walk

    assert feed.ALGORITHM == walk.ALGORITHM == "patch_walk/2"


@pytest.mark.parametrize(
    ("named", "older"),
    [
        ("patch_walk/1", True),
        ("patch_walk/1, patch_walk/0", True),
        ("patch_walk/3", False),
        ("patch_walk/1, patch_walk/3", False),  # a newer one is there: updating can reach it
        ("other_walk/1", False),
        ("x", False),
        ("", False),
        (None, False),
    ],
)
def test_an_exchange_that_names_only_older_algorithms_is_told_apart(named, older) -> None:
    assert feed.only_older(named) is older


def test_an_exchange_that_names_only_an_older_algorithm_says_no_update_helps() -> None:
    """A build offered only `patch_walk/1` (ruled 2026-11-27: never published) says what it read
    and what it reads, and that updating changes nothing, which is the reverse of what an older
    build offered only a newer algorithm reads. Both have the page's words (`en.ts`) and §32 step
    4's: the shared opening is held by the test above, this the clause that tells them apart."""
    from datetime import date

    older = feed.sentence_for("algorithm_unknown", detail="patch_walk/1")
    assert older == (
        "This build reads patch_walk/2; LoonSec's last exchange named only patch_walk/1, which older builds read. "
        "Nothing on this instance needs updating; report it if it lasts a day. This instance holds no copy yet."
    )
    assert feed.sentence_for("algorithm_unknown", as_of=date(2026, 11, 23), detail="patch_walk/3") == (
        "This build reads patch_walk/2; LoonSec's last exchange named only patch_walk/3. If the next exchange names the "
        "same, update LoonInspect. Showing the copy dated 2026-11-23."
    )
    clause = ", which older builds read. Nothing on this instance needs updating; report it if it lasts a day."
    assert clause in older and clause in _EN_TS
    section = re.sub(r"\s+", " ", _RUNBOOK.split('\n## 32. "', 1)[1].split("\n## ", 1)[0]).replace("*", "")
    assert "…, which older builds read. Nothing on this instance needs updating…" in section
    assert "… If the next exchange names the same, update LoonInspect." in section

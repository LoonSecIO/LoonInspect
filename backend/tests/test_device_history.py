"""Truthful history values and policy eligibility independent of the database (#605)."""

from app.api.device_history import bounded, choices_for, found, group_documents, value_for
from app.changes.policy import EffectivePolicy, Overrides
from app.observations.history_capture import assessment_totals


def test_counts_are_uncapped_build_finding_pairs_and_unknown_is_not_zero():
    def app(version, total, critical):
        return {
            "app": {"name": "Browser", "bundleId": "org.browser", "version": version},
            "vuln": {
                "assessment": "covered",
                "corpusAsOf": "2026-09-20",
                "vulnIDs": ["CVE-1"],
                "vulnIDsTruncated": True,
                "counts": {"total": total, "severity": {"critical": critical}},
            },
        }

    first = app("1", 50, 4)
    result = assessment_totals({"app": [first, first, app("2", 2, 1), {"app": {"name": "Unknown"}}]})
    assert result == {"total": 52, "critical": 5, "covered": 2, "outside": 1, "corpus": ["2026-09-20"]}
    assert assessment_totals({})["total"] is None
    assert assessment_totals({"app": [{"app": {}, "vuln": {"assessment": "off"}}]})["critical"] is None
    assert assessment_totals({"app": [app("3", 0, 0)]})["total"] == 0


def test_policy_limits_scalar_and_entry_choices_and_metrics():
    policy = EffectivePolicy(
        Overrides(
            fields={"security.firewallEnabled": False}, entries={"application.version": False}, muted_extension_attributes=("7",)
        )
    )
    docs = {
        "applications": [
            {"name": "Browser", "bundleId": "org.browser", "path": "/Applications/Browser.app"},
            {"name": "System", "path": "/System/Applications/System.app"},
        ],
        "extension_attributes": [{"definitionId": "7", "values": ["secret"]}],
    }
    choices = choices_for(docs, policy, 1)
    assert not choices["security.firewallEnabled"]["enabled"]
    assert all(not c["enabled"] for c in choices.values() if c.get("field") == "version" and c.get("kind"))
    assert all(not c["enabled"] for c in choices.values() if c.get("kind") == "extension_attribute")
    policy = EffectivePolicy(Overrides(entries={"application.removed": False}))
    assert not choices_for({}, policy, 1)["applications.count"]["enabled"]


def test_absence_zero_false_and_multiversion_remain_distinct():
    choices = choices_for({}, EffectivePolicy(), 1)
    firewall = choices["security.firewallEnabled"]
    assert value_for(firewall, {"security": {"firewallEnabled": False}}, [], None, 1) == {"state": "present", "value": False}
    assert value_for(firewall, {}, ["security"], None, 1)["state"] == "not_observed"
    assert value_for(firewall, {}, [], None, 1)["state"] == "outside_aperture"
    assert value_for(choices["applications.count"], {"applications": []}, [], None, 1)["value"] == 0
    assert value_for(choices["findings.total"], {"applications": []}, [], None, 1)["state"] == "not_recorded"
    docs = {"applications": [{"name": "B", "version": "1"}, {"name": "B", "version": "2"}]}
    choice = next(
        c for c in choices_for(docs, EffectivePolicy(), 1).values() if c.get("kind") == "application" and c["field"] == "version"
    )
    assert value_for(choice, docs, [], None, 1)["value"] == ["1", "2"]


def test_extension_attribute_selection_survives_rename_and_shows_first_value():
    policy = EffectivePolicy()
    docs = {"extension_attributes": [{"definitionId": "42", "_label": "Old name", "values": ["first", "second"]}]}
    choice = next(c for c in choices_for(docs, policy, 7).values() if c.get("kind") == "extension_attribute")
    docs["extension_attributes"][0]["_label"] = "New name"
    renamed = choices_for(docs, policy, 7)[choice["key"]]
    assert renamed["name"] == "New name" and renamed["identity"] == {"definitionId": "42"}
    assert value_for(renamed, docs, [], None, 7)["value"] == "first"
    other = next(c for c in choices_for(docs, policy, 8).values() if c.get("kind") == "extension_attribute")
    assert other["key"] != choice["key"]


def test_last_check_in_uses_only_the_recorded_clock():
    choice = choices_for({}, EffectivePolicy(), 1)["observation.lastCheckIn"]
    assert choice["enabled"]
    assert value_for(choice, {}, [], None, 1)["state"] == "not_recorded"
    assert value_for(choice, {}, [], {"lastCheckIn": "2026-09-20T12:00:00Z"}, 1)["value"] == "2026-09-20T12:00:00Z"


def test_group_flags_only_combine_identical_booleans_for_the_same_jamf_id():
    rows = [
        {"groupId": 7, "smartGroup": False, "_label": "Pilot"},
        {"groupId": "7"},  # A missing flag does not contradict the observed one.
        {"groupId": "07", "smartGroup": True},
        {"groupId": True, "smartGroup": True},  # A boolean cannot identify a group.
    ]
    assert group_documents(rows) == [
        {"groupId": "7", "_label": "Pilot", "smartGroup": False},
        {"groupId": "07", "_label": None, "smartGroup": True},
    ]
    for conflicting in (True, 0, {"value": False}):
        assert group_documents([*rows, {"groupId": "7", "smartGroup": conflicting}])[0] == {"groupId": "7", "_label": "Pilot"}


class _Counted(dict):
    """An inventory entry that counts how often anything asks it for a field."""

    reads = 0

    def get(self, key, default=None):
        _Counted.reads += 1
        return super().get(key, default)


def _apps(count, entry=dict):
    return [
        entry(name=f"App {n}.app", bundleId=f"org.example.app{n}", path=f"/Applications/App {n}.app", version=str(n))
        for n in range(count)
    ]


def _app_version(choice):
    return choice.get("kind") == "application" and choice["field"] == "version"


def test_sampling_every_choice_of_a_large_mac_reads_each_application_a_bounded_number_of_times():
    # A point read samples every choice it lists or searches: four per application. Sampled through
    # one index, a Mac with N applications costs its three identity fields per application, once,
    # where a scan of the section per choice read every application for every choice (3N x N).
    count = 1000
    docs = {"applications": _apps(count, _Counted)}
    choices = choices_for(docs, EffectivePolicy(), 1)
    _Counted.reads, index = 0, {}
    samples = {key: value_for(choice, docs, [], None, 1, index=index) for key, choice in choices.items()}
    assert _Counted.reads <= 3 * count
    versions = {c["identity"]["name"]: samples[key]["value"] for key, c in choices.items() if _app_version(c)}
    assert versions == {f"App {n}.app": str(n) for n in range(count)}


def test_an_indexed_sample_answers_exactly_as_a_scan_does():
    docs = {
        "applications": [
            {"name": "B", "version": "1"},
            {"name": "B", "version": "2"},  # Two copies of one identity: both values, in recorded order.
            {"name": ["listed"], "bundleId": "org.odd", "version": "3"},  # An identity value a dict cannot key.
            {"name": 1, "version": "4"},
        ],
        "extension_attributes": [{"definitionId": "42", "values": ["first", "second"]}],
        "group_memberships": [{"groupId": "7", "smartGroup": True}],
    }
    policy = EffectivePolicy(Overrides(minimum_level="low"))  # Every field on: each kind is sampled.
    choices = list(choices_for(docs, policy, 7).values())
    group = next(c for c in choices if c.get("kind") == "group_membership")
    version = next(c for c in choices if _app_version(c) and c["identity"]["name"] == "B")
    saved = [
        {**group, "identity": {"groupId": 8}},  # A saved slot for a group this state lacks, its ID a number.
        {**version, "identity": {"name": "B", "path": None, "bundleId": None}},  # Keys as a saved layout orders them.
    ]
    index = {}
    for choice in [*choices, *saved]:
        scanned = value_for(choice, docs, [], None, 7, group_memberships_complete=True)
        assert value_for(choice, docs, [], None, 7, group_memberships_complete=True, index=index) == scanned
    assert value_for(saved[1], docs, [], None, 7, index=index)["value"] == ["1", "2"]
    listed = next(c for c in choices if _app_version(c) and c["identity"]["name"] == ["listed"])
    assert value_for(listed, docs, [], None, 7, index=index)["value"] == "3"


def test_a_bounded_list_keeps_every_field_and_shares_the_rest_across_sections():
    docs = {
        "applications": _apps(2000),
        "extension_attributes": [{"definitionId": str(n), "values": ["v"]} for n in range(30)],
        "group_memberships": [{"groupId": str(n)} for n in range(400)],
    }
    choices = list(choices_for(docs, EffectivePolicy(), 1).values())
    fields = [c["key"] for c in choices if not c.get("kind")]
    kept = bounded(choices, 600)
    keys = [c["key"] for c in kept]
    assert len(kept) == 600 and keys == [c["key"] for c in choices if c["key"] in set(keys)]  # In their own order.
    assert [c["key"] for c in kept if not c.get("kind")] == fields
    per_section = {s: sum(c.get("section") == s and bool(c.get("kind")) for c in kept) for s in docs}
    # The small section whole; the two large ones share what is left evenly.
    assert per_section["extension_attributes"] == 30
    assert abs(per_section["applications"] - per_section["group_memberships"]) <= 1
    assert bounded(choices, len(choices)) == choices


def test_search_reads_the_label_identity_and_value_customize_shows():
    docs = {"applications": [{"name": "Browser.app", "bundleId": "org.browser", "path": "/Applications/Browser.app"}]}
    policy = EffectivePolicy()
    version = next(c for c in choices_for(docs, policy, 1).values() if _app_version(c))
    observed = {"applications": [{**docs["applications"][0], "version": "12.4"}]}
    sampled = {**version, "sample": value_for(version, observed, [], None, 1)}
    assert all(found(sampled, needle) for needle in ("browser.app · version", "org.browser", "/applications/", "12.4"))
    missing = {**version, "sample": value_for(version, docs, [], None, 1)}
    assert missing["sample"]["state"] == "not_observed" and not found(missing, "null") and not found(missing, "12.4")


def test_every_reason_the_summary_worker_records_has_words_on_the_history_card():
    """The card shows nothing for a code it does not know, so a new reason needs its words (#1240)."""
    from pathlib import Path

    from app.observations.history_capture import EXPIRED_PAUSED, EXPIRED_WAITING
    from app.summaries.diagnostics import REASONS

    source = Path(__file__).resolve().parents[2] / "frontend/src/features/devices/historyCopy.ts"
    words = source.read_text(encoding="utf-8").split("summaryReasons: {")[1].split("} as Record")[0]
    missing = [reason for reason in (*REASONS, EXPIRED_WAITING, EXPIRED_PAUSED) if f"\n    {reason}: " not in words]
    assert not missing

import pytest

from app.changes.policy import FIELD_DATA_TYPES, FIELD_RULES, EffectivePolicy, Overrides
from app.core.attribute_registry import inventory_attributes


def test_every_device_rule_has_one_typed_classified_registry_entry():
    rules = {rule.key for rule in FIELD_RULES if rule.section != "definition"}
    entries = inventory_attributes(EffectivePolicy(Overrides(fields={"hardware.serialNumber": False})))
    indexed = {entry.key: entry for entry in entries}
    assert len(entries) == len(indexed) == len(rules)
    assert set(FIELD_DATA_TYPES) == rules
    assert indexed.keys() == {f"field:{key}" for key in rules}
    assert {entry.dataType for entry in entries} == {"string", "integer", "boolean", "date"}
    assert {entry.classification for entry in entries} == {"identifier", "personal", "plain"}
    assert indexed["field:hardware.serialNumber"].classification == "identifier"
    assert not indexed["field:hardware.serialNumber"].tracked
    assert indexed["field:user_and_location.email"].classification == "personal"


@pytest.mark.parametrize("field", ["assetTag", "barcode1", "barcode2"])
def test_asset_identifiers_are_classified_for_breakdowns(field):
    entries = inventory_attributes(EffectivePolicy())
    entry = next(item for item in entries if item.key == f"field:general.{field}")
    assert entry.model_dump(by_alias=True)["class"] == "identifier"

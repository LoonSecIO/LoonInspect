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
    assert all(entry.chartable == (entry.classification == "plain") for entry in entries)
    assert indexed["field:hardware.serialNumber"].classification == "identifier"
    assert not indexed["field:hardware.serialNumber"].tracked
    assert indexed["field:user_and_location.email"].classification == "personal"


@pytest.mark.parametrize(
    "field",
    [
        "general.name",
        "general.assetTag",
        "general.barcode1",
        "general.barcode2",
        "purchasing.appleCareId",
        "purchasing.poNumber",
        "purchasing.purchasingAccount",
    ],
)
def test_asset_identifiers_are_classified_for_breakdowns(field):
    entry = next(item for item in inventory_attributes(EffectivePolicy()) if item.key == f"field:{field}")
    assert entry.model_dump(by_alias=True)["class"] == "identifier"


@pytest.mark.asyncio
async def test_all_inventory_definitions_use_the_field_rules():
    from app.core.attribute_registry import attribute_definition

    rules = [r for r in FIELD_RULES if r.section != "definition"]
    assert len(rules) == 94
    for rule in rules:
        definition = await attribute_definition(None, f"field:{rule.key}")
        assert (definition.label, definition.reason) == (rule.label, rule.why)

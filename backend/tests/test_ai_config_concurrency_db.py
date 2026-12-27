"""Settings AI saves and removals use the revision the operator actually opened."""

# ruff: noqa: F811 — imported pytest fixtures are injected by name.
import pytest

from tests.test_ai_configs_db import (  # noqa: F401
    ADMIN,
    FIRST_URL,
    OTHER_URL,
    RACE_PATH,
    _flag_on,
    _while_held,
    accounts,
    clean,
    client,
    db,
    held_save,
    pytestmark,
)

CARD = {"baseUrl": FIRST_URL, "model": "draft", "expectedUpdatedAt": None}


async def test_save_and_remove_compare_the_original_revision(client, db, clean):
    await _flag_on(db)
    first = await client.put(RACE_PATH, json=CARD)
    assert first.status_code == 200, first.text
    revision = first.json()["updatedAt"]
    edited = {**CARD, "model": "edited", "expectedUpdatedAt": revision}
    saved = await client.put(RACE_PATH, json=edited)
    assert saved.status_code == 200, saved.text
    current = saved.json()["updatedAt"]
    assert current != revision

    for rejected in (
        await client.put(RACE_PATH, json=CARD),
        await client.put(RACE_PATH, json={**edited, "model": "outdated"}),
        await client.delete(RACE_PATH, headers={"X-Expected-Updated-At": revision}),
    ):
        assert rejected.status_code == 409, rejected.text
        detail = rejected.json()["detail"]
        assert detail["code"] == "card_changed" and detail["updatedBy"] == ADMIN[0]
        assert detail["updatedAt"].replace("+00:00", "Z") == current
    reread = (await client.get("/api/system/ai/configs")).json()["configs"]
    assert reread == [saved.json()]
    removed = await client.delete(RACE_PATH, headers={"X-Expected-Updated-At": current})
    assert removed.status_code == 204, removed.text
    # A second admin already removing the card meets the goal of Remove, but not of Save.
    absent = await client.delete(RACE_PATH, headers={"X-Expected-Updated-At": current})
    assert absent.status_code == 404, absent.text
    stale = await client.put(RACE_PATH, json={**edited, "expectedUpdatedAt": current})
    assert stale.status_code == 409 and stale.json()["detail"]["updatedAt"] is None
    assert (await client.get("/api/system/ai/configs")).json()["configs"] == []


@pytest.mark.parametrize("race", ["create", "update", "delete"])
async def test_save_cannot_overwrite_a_change_during_endpoint_validation(race, client, db, clean, held_save):
    await _flag_on(db)
    revision = None
    if race != "create":
        revision = (await client.put(RACE_PATH, json=CARD)).json()["updatedAt"]
    held_save.url = OTHER_URL
    draft = {**CARD, "expectedUpdatedAt": revision}
    late, winner = await _while_held(
        held_save,
        client.put(RACE_PATH, json={**draft, "baseUrl": OTHER_URL}),
        client.delete(RACE_PATH, headers={"X-Expected-Updated-At": revision})
        if race == "delete"
        else client.put(RACE_PATH, json={**draft, "model": "winner"}),
    )
    assert winner.status_code == (204 if race == "delete" else 200)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "card_changed"
    configs = (await client.get("/api/system/ai/configs")).json()["configs"]
    assert configs == ([] if race == "delete" else [winner.json()])

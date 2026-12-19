"""The question set's seed leaves nothing behind however it ends (#1169): a seed that fails after
the epoch loads, and a block that fails after a full seed, as a reader that fails to close would.

Its own module, so the question set's module-scoped fleet is torn down before these clear the
tenant. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import os

import pytest

from app.core import vuln
from app.core.tenancy import get_tenant_id
from app.core.vuln import NO_CORPUS, loaded_corpus
from app.mdm.jamf.client import JamfClient
from tests.agent import fleet, seed

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]


class Stopped(Exception):
    pass


def _nothing_left_in_the_process(jamf_http) -> None:
    assert loaded_corpus() is NO_CORPUS
    assert get_tenant_id() is None
    assert seed.TENANT_ID not in vuln._TENANT_TIERS
    assert JamfClient.http is jamf_http


async def test_a_seed_that_fails_after_the_epoch_loads_leaves_nothing_behind(tenant_ready, monkeypatch) -> None:
    jamf_http, at_failure = JamfClient.http, {}

    def fail_after_the_epoch_and_the_tokens():
        at_failure.update(corpus=loaded_corpus(), tenant=get_tenant_id())
        raise Stopped

    monkeypatch.setattr(fleet, "build_fleet", fail_after_the_epoch_and_the_tokens)  # called after both commits
    with pytest.raises(Stopped):
        async with seed.seeded():
            pytest.fail("the block ran although the seed failed")
    assert at_failure["corpus"] is not NO_CORPUS and at_failure["tenant"] == seed.TENANT_ID, "it failed before the epoch loaded"
    assert await seed.leftovers() == {}
    _nothing_left_in_the_process(jamf_http)


async def test_a_block_that_fails_after_a_full_seed_leaves_nothing_behind(tenant_ready) -> None:
    jamf_http = JamfClient.http
    with pytest.raises(Stopped):
        async with seed.seeded():
            seeded = await seed.leftovers()
            assert {"vuln_library_epoch", "api_tokens", "api_token_tenants", "mdm_connections", "devices"} <= seeded.keys()
            raise Stopped  # as a reader that fails to close would
    assert await seed.leftovers() == {}
    _nothing_left_in_the_process(jamf_http)

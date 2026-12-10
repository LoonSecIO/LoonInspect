"""What LoonInspect.app's shell may be told without a session (#1089): the rule, from both sides.

`GET /api/shell/runs-in-progress` names the connection a collection run is in progress on, for the
update confirmation's sentence. The shell has no session; it has the token it handed this start of
the server in the environment. With that token, the runs; without it, a refusal that says nothing,
not even a count; on a container, no route at all. tests/test_shell_runs_db.py asks it about a real
held run. Mounted on a bare FastAPI app, as tests/test_health.py mounts its router.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import shell
from app.core import runs
from app.core.config import settings

TOKEN = "6f0d2a4e8b1c4d3e9a7f2c5b8e1d4a60" * 2


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    api = FastAPI()
    api.include_router(shell.router)
    monkeypatch.setattr(settings, "instance_kind", "mac-app")
    monkeypatch.setenv(shell.SHELL_TOKEN_VARIABLE, TOKEN)
    monkeypatch.setattr(shell, "held_collection_runs", dict)  # no run held: nothing to read from a database
    return TestClient(api)


def ask(client: TestClient, token: str | None):
    return client.get("/api/shell/runs-in-progress", headers={} if token is None else {shell.SHELL_TOKEN_HEADER: token})


def test_with_the_shells_token_the_answer_is_the_runs(client: TestClient) -> None:
    answered = ask(client, TOKEN)
    assert answered.status_code == 200
    assert answered.json() == {"runs": []}  # no run in progress: an empty list, never a refusal
    assert answered.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("token", [None, "", "x", TOKEN[:-1], TOKEN + "0", TOKEN.upper()])
def test_without_it_the_answer_says_nothing(client: TestClient, token: str | None) -> None:
    refused = ask(client, token)
    assert refused.status_code == 403
    assert refused.json() == {"detail": shell.REFUSED}  # no count, no name, no run
    assert TOKEN not in refused.text and "cache-control" not in refused.headers


def test_a_session_is_not_the_proof(client: TestClient) -> None:
    """The route is the shell's: a signed-in page reads runs from /api/runs, with its own permissions."""
    signed_in = {"Cookie": "loon_session=a-session", "Authorization": "Bearer x"}
    refused = client.get("/api/shell/runs-in-progress", headers=signed_in)
    assert refused.status_code == 403


def test_a_server_started_without_a_token_answers_no_one(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    for value in (None, ""):
        if value is None:
            monkeypatch.delenv(shell.SHELL_TOKEN_VARIABLE)
        else:
            monkeypatch.setenv(shell.SHELL_TOKEN_VARIABLE, value)
        assert ask(client, "").status_code == 403
        assert ask(client, TOKEN).status_code == 403


def test_a_container_has_no_such_route(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "instance_kind", "container")
    absent = ask(client, TOKEN)
    assert (absent.status_code, absent.json()) == (404, {"detail": "Not Found"})  # as a path nothing serves answers


def test_only_collection_runs_are_held_ones_to_ask_about(monkeypatch: pytest.MonkeyPatch) -> None:
    """A device sweep and a catalog refresh run again on their schedule, which the confirmation's sentence
    says; a webhook run, one computer's update and a re-emit are not collection runs. A run the stop has
    taken is not in progress any more, and a run with no tenant has no row to name."""
    tenant, other = uuid.uuid4(), uuid.uuid4()
    held = {
        (sweep := uuid.uuid4()): runs._Held(tenant, runs.LOCK_DEVICE_SWEEP, None),
        (catalog := uuid.uuid4()): runs._Held(other, runs.LOCK_CATALOG, None),
        uuid.uuid4(): runs._Held(tenant, runs.LOCK_WEBHOOK, None),
        uuid.uuid4(): runs._Held(tenant, runs.LOCK_DEVICE_REFRESH, None),
        uuid.uuid4(): runs._Held(tenant, runs.LOCK_RE_EMIT, None),
        uuid.uuid4(): runs._Held(None, runs.LOCK_DEVICE_SWEEP, None),
        (ending := uuid.uuid4()): runs._Held(tenant, runs.LOCK_DEVICE_SWEEP, None),
    }
    monkeypatch.setattr(runs, "_held", held)
    monkeypatch.setattr(runs, "_ending", {ending: held[ending]})
    assert runs.held_collection_runs() == {tenant: [sweep], other: [catalog]}

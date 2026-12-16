"""A refusal that can come again at once is written once a run, then counted (app.core.audit.audit_repeated).

No database: a run's mechanics with the clock in the test's hands, the `.repeated` record that closes a run, the limit
on how many runs are held, the write when the process exits, and the passkey sign-in route's refusals as a browser's
page reaches it. The password sign-in's locked pair, which needs its lockout row, is tests/test_audit_repeats_db.py.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.core import audit
from app.core.audit import AuditAction, audit_repeated
from app.core.context import ClientInfo, reset_client, reset_request_id, set_client, set_request_id

START = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
ORIGIN = "https://inspect.example.com"
SIGN_IN = "/api/auth/login/passkey"
BACKEND = Path(__file__).resolve().parents[1]
REPEATED = {"several_addresses": False, "several_keys": False}


class _Clock:
    """`audit._now`, moved by the test."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    clock = _Clock()
    monkeypatch.setattr(audit, "_now", clock)
    return clock


@pytest.fixture
def trail(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Every record the audit trail is handed, in order, kept here rather than in a file."""
    records: list[dict] = []
    trail_logger = logging.getLogger("tests.audit_repeats.trail")
    handler = logging.Handler()
    handler.emit = lambda record: records.append(json.loads(record.getMessage()))
    trail_logger.handlers, trail_logger.propagate = [handler], False
    trail_logger.setLevel(logging.INFO)
    monkeypatch.setattr(audit, "_audit_logger", lambda tenant_key: trail_logger)
    return records


@contextmanager
def _from(ip: str | None, user_agent: str = "Browser/1.0", request_id: str | None = None) -> Iterator[None]:
    client = set_client(ClientInfo(ip=ip, user_agent=user_agent))
    request = set_request_id(request_id) if request_id else None
    try:
        yield
    finally:
        if request is not None:
            reset_request_id(request)
        reset_client(client)


def _refused(reason: str = "unreadable", **metadata: str) -> bool:
    return audit_repeated(AuditAction.PASSKEY_REFUSED, key=reason, reason=reason, **metadata)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _actions(trail: list[dict]) -> list[tuple[str, int | None]]:
    return [(record["action"], record["metadata"].get("repeated")) for record in trail]


# --- a run ----------------------------------------------------------------------------------------------------------


def test_the_first_refusal_of_a_run_is_written_and_the_same_one_again_is_counted(clock, trail) -> None:
    with _from("192.0.2.1"):
        assert _refused() is True
        for _ in range(99):
            clock.advance(milliseconds=100)
            assert _refused() is False
    assert [(r["action"], r["outcome"], r["ip"], r["metadata"]) for r in trail] == [
        ("auth.passkey.refused", "failure", "192.0.2.1", {"reason": "unreadable"})
    ]


def test_when_the_minute_is_up_one_record_says_how_many_came_after_the_first(clock, trail) -> None:
    with _from("192.0.2.1"):
        _refused()
        for _ in range(99):
            clock.advance(milliseconds=100)
            _refused()
    clock.advance(seconds=50)
    audit.audit(AuditAction.LOGOUT)
    assert _actions(trail) == [("auth.passkey.refused", None), ("auth.logout", None)]
    clock.advance(milliseconds=100)
    audit.audit(AuditAction.LOGOUT)
    assert _actions(trail)[2:] == [("auth.passkey.refused.repeated", 99), ("auth.logout", None)]
    closing = trail[2]
    assert closing["metadata"] == {
        "reason": "unreadable",
        "repeated": 99,
        "first_repeat_at": _iso(START + timedelta(milliseconds=100)),
        "last_repeat_at": _iso(START + timedelta(milliseconds=9900)),
        **REPEATED,
    }
    assert (closing["outcome"], closing["ip"], closing["user_agent"]) == ("failure", "192.0.2.1", "Browser/1.0")
    assert (closing["actor_type"], closing["tenant_id"], closing["target_type"]) == ("anonymous", None, None)


def test_a_run_with_nothing_counted_closes_without_a_record(clock, trail) -> None:
    _refused()
    clock.advance(minutes=2)
    audit.audit(AuditAction.LOGOUT)
    assert _actions(trail) == [("auth.passkey.refused", None), ("auth.logout", None)]
    assert audit._runs == {} and audit._runs_due == []


def test_after_a_run_closes_the_same_refusal_starts_the_next(clock, trail) -> None:
    _refused()
    clock.advance(seconds=1)
    _refused()
    clock.advance(minutes=1)
    assert _refused() is True
    assert _actions(trail) == [
        ("auth.passkey.refused", None),
        ("auth.passkey.refused.repeated", 1),
        ("auth.passkey.refused", None),
    ]


def test_each_reason_is_its_own_run(clock, trail) -> None:
    for reason in ("unreadable", "not_accepted", "unreadable", "origin_mismatch", "not_accepted"):
        _refused(reason)
    assert [r["metadata"]["reason"] for r in trail] == ["unreadable", "not_accepted", "origin_mismatch"]


def test_a_run_given_an_end_lasts_until_it(clock, trail) -> None:
    until = START + timedelta(hours=1)

    def blocked() -> bool:
        return audit_repeated(
            AuditAction.LOGIN_BLOCKED,
            key=("someone@example.com", "192.0.2.1", until),
            until=until,
            attempted_email="someone@example.com",
            failure_count=5,
        )

    assert blocked() is True
    clock.advance(minutes=30)
    assert blocked() is False
    clock.advance(minutes=29, seconds=59)
    assert blocked() is False
    audit.audit(AuditAction.LOGOUT)
    assert _actions(trail) == [("auth.login.blocked", None), ("auth.logout", None)]
    clock.advance(seconds=1)
    audit.audit(AuditAction.LOGOUT)
    assert trail[2]["action"] == "auth.login.blocked.repeated"
    assert trail[2]["metadata"] == {
        "attempted_email": "someone@example.com",
        "failure_count": 5,
        "repeated": 2,
        "first_repeat_at": _iso(START + timedelta(minutes=30)),
        "last_repeat_at": _iso(START + timedelta(minutes=59, seconds=59)),
        **REPEATED,
    }


def test_the_closing_record_carries_the_last_repeats_metadata_user_agent_and_request_id(clock, trail) -> None:
    with _from("192.0.2.1", "Browser/1.0", "first"):
        _refused(passkey_id="p1")
    with _from("192.0.2.1", "Browser/2.0", "second"):
        _refused(passkey_id="p2")
    with _from("192.0.2.1", "Browser/3.0", "third"):
        _refused(passkey_id="p3")
    audit.write_held_runs()
    closing = trail[1]
    assert (closing["metadata"]["passkey_id"], closing["user_agent"], closing["request_id"]) == ("p3", "Browser/3.0", "third")
    assert (trail[0]["metadata"]["passkey_id"], trail[0]["request_id"]) == ("p1", "first")


def test_a_closing_record_names_an_address_only_when_every_repeat_came_from_it(clock, trail) -> None:
    with _from("192.0.2.1"):
        _refused("unreadable")
        _refused("not_accepted")
    with _from("198.51.100.7"):
        _refused("unreadable")
        _refused("not_accepted")
    with _from("203.0.113.9"):
        _refused("not_accepted")
    clock.advance(minutes=1)
    audit.audit(AuditAction.LOGOUT)
    closing = {r["metadata"]["reason"]: r for r in trail if r["action"] == "auth.passkey.refused.repeated"}
    assert (closing["unreadable"]["ip"], closing["unreadable"]["metadata"]["several_addresses"]) == ("198.51.100.7", False)
    assert (closing["not_accepted"]["ip"], closing["not_accepted"]["metadata"]["several_addresses"]) == (None, True)


def test_past_the_held_limit_new_keys_share_one_run_that_names_none_of_them(clock, trail, monkeypatch) -> None:
    monkeypatch.setattr(audit, "MAX_HELD_RUNS", 3)
    for n in range(1000):
        _refused(f"reason-{n}")
    assert len(audit._runs) == 4
    assert [r["metadata"]["reason"] for r in trail] == ["reason-0", "reason-1", "reason-2", "reason-3"]
    _refused("reason-0")
    clock.advance(minutes=1)
    audit.audit(AuditAction.LOGOUT)
    closing = [r for r in trail if r["action"] == "auth.passkey.refused.repeated"]
    moment = _iso(START)
    assert [(r["target_type"], r["target_id"], r["metadata"]) for r in closing] == [
        (None, None, {"reason": "reason-0", "repeated": 1, "first_repeat_at": moment, "last_repeat_at": moment, **REPEATED}),
        (
            None,
            None,
            {"repeated": 996, "first_repeat_at": moment, "last_repeat_at": moment, **REPEATED, "several_keys": True},
        ),
    ]


def test_held_runs_are_written_when_asked_and_forgotten_ones_are_not(clock, trail) -> None:
    _refused()
    _refused()
    audit.write_held_runs()
    assert _actions(trail) == [("auth.passkey.refused", None), ("auth.passkey.refused.repeated", 1)]
    assert audit._runs == {} and audit._runs_due == []
    _refused()
    _refused()
    audit.forget_held_runs()
    clock.advance(minutes=1)
    audit.audit(AuditAction.LOGOUT)
    assert _actions(trail)[2:] == [("auth.passkey.refused", None), ("auth.logout", None)]


def test_every_action_written_as_a_run_has_its_repeated_action() -> None:
    for action in (AuditAction.PASSKEY_REFUSED, AuditAction.LOGIN_BLOCKED):
        assert AuditAction(f"{action}.repeated")


EXITING = """
from app.core.audit import AuditAction, audit_repeated

for _ in range(3):
    audit_repeated(AuditAction.PASSKEY_REFUSED, key="unreadable", reason="unreadable")
"""


def test_a_count_still_held_is_written_to_the_file_when_the_process_exits(tmp_path) -> None:
    env = {**os.environ, "AUDIT_LOG_PATH": str(tmp_path / "audit.jsonl")}
    done = subprocess.run([sys.executable, "-c", EXITING], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    records = [json.loads(line) for line in (tmp_path / "system" / "audit.jsonl").read_text().splitlines()]
    assert _actions(records) == [("auth.passkey.refused", None), ("auth.passkey.refused.repeated", 2)]


# --- the passkey sign-in route ---------------------------------------------------------------------------------------


class _NoDatabase:
    """The sign-in route's session, which an unreadable answer is refused before it uses."""

    async def rollback(self) -> None:
        return None

    def __getattr__(self, name: str):
        raise AssertionError(f"the session was used for {name} before the answer was read")


@pytest.fixture
def sign_in_page() -> FastAPI:
    from app.api import passkeys as route
    from app.core.database import get_db
    from app.core.middleware import RequestContextMiddleware

    app = FastAPI()
    app.include_router(route.router)
    app.add_middleware(RequestContextMiddleware)
    app.dependency_overrides[get_db] = _NoDatabase
    return app


def _browser(app: FastAPI, ip: str = "192.0.2.1") -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, client=(ip, 50000))
    return httpx.AsyncClient(transport=transport, base_url=ORIGIN, headers={"User-Agent": "Browser/1.0"})


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "app.api.passkeys" and r.getMessage() == "passkey sign-in refused"]


async def test_a_minute_of_unreadable_sign_in_answers_is_one_record_and_one_warning_then_a_count(
    sign_in_page, clock, trail, caplog
) -> None:
    caplog.set_level(logging.WARNING, logger="app.api.passkeys")
    async with _browser(sign_in_page) as browser:
        for _ in range(100):
            assert (await browser.post(SIGN_IN, json={"credential": {}})).status_code == 400
        assert [(r["action"], r["ip"], r["user_agent"]) for r in trail] == [("auth.passkey.refused", "192.0.2.1", "Browser/1.0")]
        assert len(_warnings(caplog)) == 1
        clock.advance(minutes=1)
        assert (await browser.post(SIGN_IN, json={"credential": {}})).status_code == 400
    assert [(action, repeated, r["ip"]) for (action, repeated), r in zip(_actions(trail), trail, strict=True)] == [
        ("auth.passkey.refused", None, "192.0.2.1"),
        ("auth.passkey.refused.repeated", 99, "192.0.2.1"),
        ("auth.passkey.refused", None, "192.0.2.1"),
    ]
    assert len(_warnings(caplog)) == 2


async def test_the_same_refusal_from_another_address_joins_the_run_and_unnames_its_address(sign_in_page, clock, trail) -> None:
    async with _browser(sign_in_page) as browser, _browser(sign_in_page, "198.51.100.7") as other:
        for _ in range(10):
            await browser.post(SIGN_IN, json={"credential": {}})
        assert (await other.post(SIGN_IN, json={"credential": {}})).status_code == 400
    assert [r["ip"] for r in trail] == ["192.0.2.1"]
    audit.write_held_runs()
    assert (trail[1]["metadata"]["repeated"], trail[1]["ip"], trail[1]["metadata"]["several_addresses"]) == (10, None, True)

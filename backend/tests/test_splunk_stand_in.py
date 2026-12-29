"""The Splunk stand-in (`scripts/splunk_stand_in.py`), held to what LoonInspect's own delivery sends and reads.

Two directions. The real fixture goes through `_attempt_delivery` over a real socket and must be kept event for event, so
the tool cannot drift from the wire. Each answer it can be told to give must come out as the failure an operator would
see, with the events kept or not as `docs/splunk-stand-in.md` says, or a retry tried against it proves nothing.
"""

from __future__ import annotations

import json
import stat
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from queue import SimpleQueue
from types import SimpleNamespace

import httpx
import pytest

from app.core import outbox
from app.core.outbox import _attempt_delivery, hec_events
from app.core.runs import LOCK_DEVICE_SWEEP, TRIGGER_SWEEP, RunContext, reset_run, set_run
from scripts import splunk_stand_in as tool
from tests.test_hec_fanout import FIXTURE, _stored
from tests.test_inventory_snapshot import _RUN_ID, _WINDOW

ONE = {"event": {"event": "destination.test"}, "time": 1788480942.45, "host": "mac-1", "source": "acme.jamfcloud.com"}


@pytest.fixture
def start(tmp_path: Path) -> Iterator[Callable[..., SimpleNamespace]]:
    """Starts a stand-in on a free port; each call may choose its settings."""
    running = []

    def _start(**settings) -> SimpleNamespace:
        folder = tool.Folder(tmp_path / f"folder-{len(running)}")
        folder.make()
        folder.token.write_text("the-right-token\n")
        # The server writes the response before printing the outcome. Count finished
        # requests so assertions on captured output can wait for the handler too.
        finished: SimpleQueue[None] = SimpleQueue()

        class LoggedStandIn(tool.StandIn):
            def process_request_thread(self, request, client_address):
                try:
                    super().process_request_thread(request, client_address)
                finally:
                    finished.put(None)

        def wait_for_output(count=1):
            for _ in range(count):
                finished.get(timeout=5)

        server = LoggedStandIn(("127.0.0.1", 0), folder, **settings)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        running.append((server, thread))
        return SimpleNamespace(
            folder=folder, wait_for_output=wait_for_output, url=f"http://127.0.0.1:{server.server_address[1]}{tool.COLLECTOR[0]}"
        )

    yield _start
    for server, thread in running:
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.fixture
def snapshot() -> dict:
    """One Mac's stored `device.inventory` payload, from the real fixture."""
    context = RunContext(
        id=_RUN_ID,
        connection_id=1,
        collection_id=4,
        trigger=TRIGGER_SWEEP,
        comparison="delta",
        lock_class=LOCK_DEVICE_SWEEP,
        window_start=_WINDOW,
    )
    token = set_run(context)
    try:
        return _stored(json.loads(FIXTURE.read_text()))
    finally:
        reset_run(token)


def _kept(folder: tool.Folder) -> list[dict]:
    if not folder.events.exists():
        return []
    return [json.loads(line)["hec"] for line in folder.events.read_text().splitlines()]


async def _deliver(url: str, payload: dict, token: str = "the-right-token") -> tuple[bool, str | None]:
    destination = SimpleNamespace(type="splunk_hec", auth_type="splunk_hec", auth_secret_encrypted=token, url=url)
    async with httpx.AsyncClient() as client:
        return await _attempt_delivery(client, destination, SimpleNamespace(payload=payload))


def _post(url: str, content: bytes, **headers: str) -> httpx.Response:
    return httpx.post(url, content=content, headers={"Authorization": "Splunk the-right-token", **headers}, timeout=5)


# --- what LoonInspect sends -------------------------------------------------------------


async def test_a_real_snapshot_is_kept_event_for_event(start, snapshot: dict) -> None:
    stand_in = start()
    assert await _deliver(stand_in.url, snapshot) == (True, None)
    kept = _kept(stand_in.folder)
    assert len(kept) == 107
    assert kept == json.loads(json.dumps(hec_events(snapshot)))


async def test_a_snapshot_split_into_several_requests_is_kept_whole(start, snapshot: dict, monkeypatch) -> None:
    monkeypatch.setattr(outbox.settings, "splunk_hec_max_request_bytes", 20_000)
    stand_in = start(max_bytes=20_000)
    assert await _deliver(stand_in.url, snapshot) == (True, None)
    assert _kept(stand_in.folder) == json.loads(json.dumps(hec_events(snapshot)))


async def test_a_request_over_the_limit_is_the_413_an_operator_would_see(start, snapshot: dict) -> None:
    stand_in = start(max_bytes=20_000)
    landed, failure = await _deliver(stand_in.url, snapshot)
    assert not landed
    assert failure.startswith("HTTP 413:")
    assert _kept(stand_in.folder) == []


# --- the token --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "status", "code"),
    [
        (None, 401, 2),
        ("Bearer the-right-token", 401, 3),
        ("Splunk", 401, 3),
        ("Splunk the-wrong-token", 403, 4),
    ],
)
def test_a_request_without_the_token_is_refused_and_the_token_is_not_printed(start, capsys, header, status, code) -> None:
    stand_in = start()
    headers = {} if header is None else {"Authorization": header}
    answer = httpx.post(stand_in.url, json=ONE, headers=headers, timeout=5)
    assert (answer.status_code, answer.json()["code"]) == (status, code)
    assert _kept(stand_in.folder) == []
    stand_in.wait_for_output()
    printed = capsys.readouterr().out
    assert f"{status}  " in printed
    assert "the-right-token" not in printed
    assert "the-wrong-token" not in printed


async def test_a_learning_stand_in_keeps_to_the_first_token(start) -> None:
    stand_in = start(learn=True)
    assert await _deliver(stand_in.url, ONE["event"], "first") == (True, None)
    landed, failure = await _deliver(stand_in.url, ONE["event"], "second")
    assert not landed
    assert failure.startswith("HTTP 403:")
    assert await _deliver(stand_in.url, ONE["event"], "first") == (True, None)
    assert "first" not in stand_in.folder.learned.read_text()
    assert len(_kept(stand_in.folder)) == 2


# --- the answers it can be told to give -------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "failure", "kept"),
    [
        ("busy", "HTTP 503:", 0),
        ("full", "HTTP 429:", 0),
        ("error", "HTTP 500:", 0),
        ("disabled", "HTTP 403:", 0),
        ("bad-token", "HTTP 403:", 0),
        ("wrong-index", "HTTP 400:", 0),
        ("too-large", "HTTP 413:", 0),
        ("hang-up", "The endpoint returned an invalid HTTP response", 0),
        ("lose-answer", "The endpoint returned an invalid HTTP response", 1),
    ],
)
async def test_each_failure_reaches_loon_inspect_and_the_retry_lands(start, answer: str, failure: str, kept: int) -> None:
    stand_in = start()
    stand_in.folder.set_answer(answer, 1)
    landed, said = await _deliver(stand_in.url, ONE["event"])
    assert not landed
    assert said.startswith(failure)
    assert len(_kept(stand_in.folder)) == kept
    assert await _deliver(stand_in.url, ONE["event"]) == (True, None)
    assert len(_kept(stand_in.folder)) == kept + 1


async def test_a_slow_answer_outlasts_the_deadline_with_the_events_already_kept(start, monkeypatch) -> None:
    monkeypatch.setattr(outbox, "_EXCHANGE_SECONDS", 0.2)
    stand_in = start(hold=1.0)
    stand_in.folder.set_answer("slow", 1)
    landed, said = await _deliver(stand_in.url, ONE["event"])
    assert not landed
    assert said.startswith("The endpoint timed out")
    assert len(_kept(stand_in.folder)) == 1


def test_a_chosen_answer_is_counted_down_and_then_accepts(start) -> None:
    stand_in = start()
    stand_in.folder.set_answer("busy", 2)
    content = json.dumps(ONE).encode()
    assert [_post(stand_in.url, content).status_code for _ in range(4)] == [503, 503, 200, 200]
    stand_in.folder.set_answer("error", None)
    assert [_post(stand_in.url, content).status_code for _ in range(3)] == [500, 500, 500]


def test_every_named_answer_does_something() -> None:
    """`answer` offers these names; one the handler does not act on would be accepted silently."""
    assert set(tool.ANSWERS) == {*tool.REFUSALS, "ok", "too-large", "hang-up", "lose-answer", "slow"}


# --- the request itself -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "code", "position", "kept"),
    [
        (b"", 5, 0, 0),
        (b"  \n", 5, 0, 0),
        (b"[]", 5, 0, 0),
        (b"not json", 6, 0, 0),
        (b"\xff\xfe", 6, 0, 0),
        (b'"text"', 6, 0, 0),
        (b'{"event": NaN}', 6, 0, 0),
        (b"[" * 100_000, 6, 0, 0),
        (b'{"time": 1}', 12, 0, 0),
        (b'{"event": ""}', 13, 0, 0),
        (b'{"event": "a", "index": "other"}', 7, 0, 0),
        (b'{"event": "a", "fields": {"b": {"c": 1}}}', 15, 0, 0),
        (b'{"event": "a"}{"event": "b"} {"event"', 6, 2, 2),
        (b'[{"event": "a"}, {"time": 1}, {"event": "c"}]', 12, 1, 1),
    ],
)
def test_a_bad_body_is_refused_where_splunk_refuses_it(start, body: bytes, code: int, position: int, kept: int) -> None:
    stand_in = start()
    answer = _post(stand_in.url, body)
    assert answer.status_code == 400
    assert (answer.json()["code"], answer.json()["invalid-event-number"]) == (code, position)
    assert len(_kept(stand_in.folder)) == kept


def test_the_wrong_path_and_the_health_check_answer(start) -> None:
    stand_in = start()
    root = stand_in.url.removesuffix(tool.COLLECTOR[0])
    assert _post(f"{root}/services/collectr", b"{}").status_code == 404
    assert httpx.get(f"{root}/services/collector/health", timeout=5).json() == {"text": "HEC is healthy", "code": 17}
    for path in tool.COLLECTOR:
        assert _post(root + path, json.dumps(ONE).encode()).json() == {"text": "Success", "code": 0}


def test_a_compressed_body_is_refused_rather_than_misread(start) -> None:
    stand_in = start()
    assert _post(stand_in.url, b"\x1f\x8b", **{"Content-Encoding": "gzip"}).status_code == 400
    assert _kept(stand_in.folder) == []


# --- what it keeps ----------------------------------------------------------------------


def test_nothing_is_accepted_that_could_not_be_kept(start, capsys) -> None:
    stand_in = start(max_kept=400)
    content = json.dumps(ONE).encode()
    statuses = [_post(stand_in.url, content).status_code for _ in range(4)]
    assert statuses[0] == 200
    assert statuses[-1] == 503
    assert len(_kept(stand_in.folder)) == statuses.count(200)
    stand_in.wait_for_output(len(statuses))
    assert "--max-mb" in capsys.readouterr().out


def test_an_unwritable_file_is_busy_and_says_why(start, capsys) -> None:
    stand_in = start()
    stand_in.folder.events.mkdir()
    assert _post(stand_in.url, json.dumps(ONE).encode()).status_code == 503
    stand_in.wait_for_output()
    assert "could not be written" in capsys.readouterr().out


def test_what_it_keeps_is_readable_by_this_account_only(start) -> None:
    stand_in = start(learn=True)
    _post(stand_in.url, json.dumps(ONE).encode())
    modes = {path: stat.S_IMODE(path.stat().st_mode) for path in (stand_in.folder.events, stand_in.folder.learned)}
    assert set(modes.values()) == {0o600}
    assert stat.S_IMODE(stand_in.folder.home.stat().st_mode) == 0o700


def test_a_senders_text_cannot_steer_the_terminal(start, capsys) -> None:
    stand_in = start()
    _post(stand_in.url, json.dumps({**ONE, "sourcetype": "loon\x1b[2J"}).encode())
    stand_in.wait_for_output()
    assert "\x1b" not in capsys.readouterr().out


def test_an_unexpected_failure_is_one_line_and_no_answer(start, capsys) -> None:
    stand_in = start()
    stand_in.folder.token.unlink()
    with pytest.raises(httpx.RemoteProtocolError):
        _post(stand_in.url, json.dumps(ONE).encode())
    stand_in.wait_for_output()
    printed = capsys.readouterr()
    assert "the sender got no answer" in printed.out
    assert "Traceback" not in printed.out + printed.err


# --- the commands -----------------------------------------------------------------------


def test_show_counts_events_and_repeats_and_clear_deletes_them(start, capsys) -> None:
    stand_in = start()
    where = ["--folder", str(stand_in.folder.home)]
    assert tool.main(["show", *where]) == 1
    assert "Press Test" in capsys.readouterr().err
    for _ in range(2):
        _post(stand_in.url, json.dumps({**ONE, "sourcetype": "loon:run"}).encode())
    assert tool.main(["show", *where]) == 0
    printed = capsys.readouterr().out
    assert "2 events in 2 requests" in printed
    assert "2  loon:run" in printed
    assert "Repeats  1" in printed
    assert "acme.jamfcloud.com" in printed
    assert tool.main(["clear", *where]) == 0
    assert not stand_in.folder.events.exists()
    assert tool.main(["clear", *where]) == 0


def test_answer_needs_a_running_stand_in_and_a_folder_has_only_one(tmp_path: Path, capsys) -> None:
    where = ["--folder", str(tmp_path / "home")]
    assert tool.main(["answer", "busy", *where]) == 1
    assert "Start one with `run`" in capsys.readouterr().err
    folder = tool.Folder(tmp_path / "home")
    folder.make()
    assert folder.claim()
    try:
        assert tool.main(["answer", "busy", "--times", "3", *where]) == 0
        assert json.loads(folder.answer.read_text()) == {"answer": "busy", "left": 3}
        assert tool.main(["run", "--port", "0", *where]) == 1
        assert "already running" in capsys.readouterr().err
    finally:
        folder.release()


def test_a_port_in_use_says_how_to_find_who_has_it(start, tmp_path: Path, capsys) -> None:
    port = httpx.URL(start().url).port
    assert tool.main(["run", "--port", str(port), "--folder", str(tmp_path / "second")]) == 1
    assert f"lsof -nP -iTCP:{port} -sTCP:LISTEN" in capsys.readouterr().err

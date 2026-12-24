#!/usr/bin/env python3
"""A stand-in for Splunk's HTTP Event Collector, to try a Splunk destination with no Splunk to send to.

It checks the token, answers with the status codes Splunk documents for HEC, keeps every event it accepts, and can
refuse or fail on purpose, so a delivery's retries can be watched. `docs/splunk-stand-in.md` is the guide.

    python3 backend/scripts/splunk_stand_in.py run                      # listen on 127.0.0.1:8088
    python3 backend/scripts/splunk_stand_in.py answer busy --times 3    # refuse the next three requests, then accept
    python3 backend/scripts/splunk_stand_in.py show                     # what has arrived
    python3 backend/scripts/splunk_stand_in.py clear                    # delete the events it kept

It is a developer's tool and never part of the product: the image does not carry `scripts/`, and nothing in `app/`
imports it. It is not Splunk either. It indexes nothing and searches nothing, applies no `props.conf`, and speaks plain
HTTP only, so an event it accepts is evidence about the request, not about a real Splunk.

A 200 means the events are already in the file. That is the one promise the tool makes, and the order in `_collect`
keeps it: a request whose events cannot be kept is refused, and LoonInspect sends it again.

Standard library only, and no syntax newer than Python 3.9, so the `python3` a Mac already has can run it.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path.home() / ".looninspect-splunk-stand-in"  # outside every checkout: what lands here is a fleet's inventory
COLLECTOR = ("/services/collector", "/services/collector/event", "/services/collector/event/1.0")
HEALTH = ("/services/collector/health", "/services/collector/health/1.0")
INDEX = "main"  # the one index its token may write; LoonInspect never names one
DRAIN_BYTES = 64 * 1024 * 1024  # how much of a refused body is read away, so the sender sees the answer and not a reset

# HTTP status, HEC code and text, from Splunk's "Troubleshoot HTTP Event Collector" page (10.8, read 2026-12-24).
SUCCESS = (200, 0, "Success")
TOKEN_DISABLED = (403, 1, "Token disabled")
TOKEN_REQUIRED = (401, 2, "Token is required")
BAD_AUTHORIZATION = (401, 3, "Invalid authorization")
BAD_TOKEN = (403, 4, "Invalid token")
NO_DATA = (400, 5, "No data")
BAD_FORMAT = (400, 6, "Invalid data format")
BAD_INDEX = (400, 7, "Incorrect index")
SERVER_ERROR = (500, 8, "Internal server error")
BUSY = (503, 9, "Server is busy")
EVENT_REQUIRED = (400, 12, "Event field is required")
EVENT_BLANK = (400, 13, "Event field cannot be blank")
BAD_FIELDS = (400, 15, "Error in handling indexed fields")
HEALTHY = (200, 17, "HEC is healthy")
AT_CAPACITY = (429, 26, "HEC queue is at capacity and cannot process any more requests")

REFUSALS = {
    "busy": BUSY,
    "full": AT_CAPACITY,
    "error": SERVER_ERROR,
    "disabled": TOKEN_DISABLED,
    "bad-token": BAD_TOKEN,
    "wrong-index": BAD_INDEX,
}
ANSWERS = {
    "ok": "accept, as a healthy Splunk does",
    "busy": "refuse with 503, a Splunk that is too busy",
    "full": "refuse with 429, a Splunk whose queue is full",
    "error": "refuse with 500",
    "disabled": "refuse with 403, a token that was turned off",
    "bad-token": "refuse with 403, a token Splunk does not know",
    "wrong-index": "refuse with 400, a token that may not write the index",
    "too-large": "refuse with 413, a request over the size limit",
    "hang-up": "close the connection without an answer, and keep nothing",
    "lose-answer": "keep the events, then close the connection without an answer",
    "slow": "keep the events, then answer later than LoonInspect waits",
}


class Problem(Exception):
    """A sentence for the person at the terminal: what failed, why, and what to do next."""


def _refuse_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


_DECODER = json.JSONDecoder(parse_constant=_refuse_constant)


def read_events(body: bytes) -> tuple[list[dict], tuple | None]:
    """The HEC event objects in one request body, and the refusal the body earns, or None.

    Several events are objects one after another, or one JSON array. Splunk reads them in order and has already indexed
    the ones before a bad one when it refuses the request (`app.core.outbox._attempt_hec_delivery` relies on that), so
    those come back beside the refusal and the caller keeps them.
    """
    try:
        text = body.decode("utf-8").strip()
    except UnicodeDecodeError:
        return [], BAD_FORMAT
    if not text:
        return [], NO_DATA
    events: list[dict] = []
    if text.startswith("["):
        try:
            found, end = _DECODER.raw_decode(text)
        except (ValueError, RecursionError):
            return [], BAD_FORMAT
        if text[end:].strip():
            return [], BAD_FORMAT
        if not found:
            return [], NO_DATA
        for event in found:
            refusal = _judge(event)
            if refusal:
                return events, refusal
            events.append(event)
        return events, None
    position = 0
    while position < len(text):
        try:
            event, position = _DECODER.raw_decode(text, position)
        except (ValueError, RecursionError):
            return events, BAD_FORMAT
        refusal = _judge(event)
        if refusal:
            return events, refusal
        events.append(event)
        while position < len(text) and text[position].isspace():
            position += 1
    return events, None


def _judge(event: object) -> tuple | None:
    if not isinstance(event, dict):
        return BAD_FORMAT
    if event.get("event") is None:
        return EVENT_REQUIRED
    if event["event"] == "":
        return EVENT_BLANK
    if event.get("index", INDEX) != INDEX:
        return BAD_INDEX
    fields = event.get("fields", {})
    if not isinstance(fields, dict) or any(isinstance(value, dict) for value in fields.values()):
        return BAD_FIELDS
    return None


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _plain(value: object) -> str:
    """Text a sender chose, safe to print in a terminal."""
    return "".join(character if character.isprintable() else "?" for character in str(value))[:120]


def _many(count: int, thing: str) -> str:
    return f"{count:,} {thing}{'' if count == 1 else 's'}"


def _write_private(path: Path, text: str) -> None:
    """Replace a small file in one step, readable by this account only."""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        file.write(text)
    part.replace(path)


class Folder:
    """The files the tool keeps, and the one state its commands share: which answer to give, and how many times."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.events = home / "events.jsonl"
        self.token = home / "token"
        self.learned = home / "learned-token.sha256"
        self.answer = home / "answer.json"
        self._lock_file = None

    def make(self) -> None:
        try:
            self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.home.chmod(0o700)
        except OSError as exc:
            raise Problem(f"{self.home} cannot be used: {exc.strerror}. Choose another folder with --folder.") from exc

    def claim(self) -> bool:
        """Whether this process is now the one stand-in that uses the folder. Held until it exits."""
        self._lock_file = open(self.home / "lock", "w")  # noqa: SIM115 - closing it would release the claim
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._lock_file.close()
            return False
        return True

    def release(self) -> None:
        if self._lock_file is not None:
            self._lock_file.close()

    def set_answer(self, name: str, times: int | None) -> None:
        _write_private(self.answer, json.dumps({"answer": name, "left": times}))

    def take_answer(self) -> str:
        """The answer the next request gets, counting it down. Called under the server's lock."""
        try:
            state = json.loads(self.answer.read_text(encoding="utf-8"))
            name, left = state["answer"], state["left"]
        except FileNotFoundError:
            return "ok"
        except (OSError, ValueError, KeyError, TypeError):
            print(f"  {self.answer} could not be read, so this request is accepted. Set it again with `answer`.", flush=True)
            return "ok"
        if name not in ANSWERS:
            return "ok"
        if left is not None:
            self.set_answer(name if left > 1 else "ok", left - 1 if left > 1 else None)
        return name

    def keep(self, events: list[dict], request: int, limit: int) -> str | None:
        """Append the events, or say why they could not be kept. All of a request or none of it."""
        received = _now()
        rows = "".join(
            json.dumps({"received": received, "request": request, "hec": event}, ensure_ascii=False) + "\n" for event in events
        ).encode("utf-8", "surrogatepass")
        try:
            with os.fdopen(os.open(self.events, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab", buffering=0) as file:
                before = file.seek(0, os.SEEK_END)
                if before + len(rows) > limit:
                    return (
                        f"{self.events.name} would pass its limit of {limit:,} bytes. "
                        "Delete what it holds with `clear`, or start it with a larger --max-mb"
                    )
                try:
                    written = file.write(rows)
                    if written != len(rows):
                        raise OSError(errno.ENOSPC, "only part of it was written")
                except OSError:
                    file.truncate(before)
                    raise
        except OSError as exc:
            return f"{self.events} could not be written: {exc.strerror}. Check the disk's free space and the folder's owner"
        return None


class StandIn(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        folder: Folder,
        *,
        learn: bool = False,
        max_bytes: int = 1_000_000,
        max_kept: int = 1024 * 1024 * 1024,
        hold: float = 30.0,
    ) -> None:
        self.folder, self.learn, self.max_bytes, self.max_kept, self.hold = folder, learn, max_bytes, max_kept, hold
        self.guard = threading.Lock()
        self.requests = 0
        super().__init__(address, _Handler)

    def handle_error(self, request: object, client_address: object) -> None:
        """One line for a request that ended early, where the default prints a traceback."""
        why = _plain(sys.exc_info()[1])
        print(f"{datetime.now():%H:%M:%S}  ---  the request ended early, and the sender got no answer: {why}", flush=True)

    def knows(self, token: str) -> bool:
        """Whether this is the token to accept. With `learn`, the first token ever offered becomes that token."""
        offered = hashlib.sha256(token.encode("utf-8", "surrogateescape")).hexdigest()
        if not self.learn:
            expected = hashlib.sha256(self.folder.token.read_text(encoding="utf-8").strip().encode("utf-8")).hexdigest()
            return hmac.compare_digest(offered, expected)
        with self.guard:
            if not self.folder.learned.exists():
                _write_private(self.folder.learned, offered)
                print(
                    "  learned this sender's token (only its SHA-256 is kept); any other token is refused from now on", flush=True
                )
            return hmac.compare_digest(offered, self.folder.learned.read_text(encoding="utf-8").strip())


class _Handler(BaseHTTPRequestHandler):
    server: StandIn
    protocol_version = "HTTP/1.1"
    timeout = 60  # a sender that stops part-way does not hold its thread for ever

    def log_message(self, *args: object) -> None:
        """Silent: `_say` prints one line for each request, and the default would print a second one."""

    def do_GET(self) -> None:
        if self.path.split("?")[0] in HEALTH:
            self._send(HEALTHY)
        else:
            self._refuse_path()

    def do_POST(self) -> None:
        if self.path.split("?")[0] not in COLLECTOR:
            self._refuse_path()
            return
        body = self._body()
        if body is not None:
            self._collect(body)

    def _collect(self, body: bytes) -> None:
        refusal, why = self._authorize()
        if refusal:
            self._send(refusal)
            self._say(refusal[0], body, f"refused: {why}. Nothing was kept")
            return
        with self.server.guard:
            answer = self.server.folder.take_answer()
        if answer in REFUSALS:
            self._send(REFUSALS[answer])
            self._say(REFUSALS[answer][0], body, f"refused on purpose ({answer}). Nothing was kept")
            return
        if answer == "too-large":
            self._send_too_large(len(body), len(body) - 1)
            self._say(413, body, "refused on purpose (too-large). Nothing was kept")
            return
        if answer == "hang-up":
            self.close_connection = True
            self._say("---", body, "hung up on purpose, without an answer. Nothing was kept")
            return

        events, refusal = read_events(body)
        trouble = None
        with self.server.guard:
            self.server.requests += 1
            if events:
                trouble = self.server.folder.keep(events, self.server.requests, self.server.max_kept)
        if trouble:
            # Busy rather than an error: the sender's retry is right, and lands once there is room.
            self._send(BUSY)
            self._say(BUSY[0], body, f"refused: {trouble}. Nothing was kept")
            return
        if refusal:
            self._send(refusal, **{"invalid-event-number": len(events)})
            kept = f"the {len(events)} before it were kept, as Splunk keeps them" if events else "nothing was kept"
            self._say(refusal[0], body, f"refused at event {len(events)} (counted from 0): {refusal[2]}; {kept}")
            return
        summary = _summary(events)
        if answer == "lose-answer":
            self.close_connection = True
            self._say("---", body, f"kept {summary}, then hung up on purpose, without an answer")
            return
        if answer == "slow":
            self._say("...", body, f"kept {summary}; answering in {self.server.hold:g} seconds, on purpose")
            time.sleep(self.server.hold)
        self._send(SUCCESS)
        self._say(200, body, f"kept {summary}")

    def _body(self) -> bytes | None:
        """The request's body, or None when it was refused before being read as events."""
        encoding = self.headers.get("Content-Encoding", "identity").lower()
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if length < 0 or encoding != "identity":
            # Splunk reads both. LoonInspect sends neither, so the tool says so instead of half-supporting them.
            self.close_connection = True
            self._send((411, 6, "Invalid data format") if length < 0 else BAD_FORMAT)
            self._say(411 if length < 0 else 400, b"", "refused: the stand-in needs an uncompressed body with a Content-Length")
            return None
        if length > self.server.max_bytes:
            self.close_connection = True
            left = min(length, DRAIN_BYTES)
            while left > 0:
                chunk = self.rfile.read(min(left, 65536))
                if not chunk:
                    break
                left -= len(chunk)
            self._send_too_large(length, self.server.max_bytes)
            self._say(413, None, f"refused: {length:,} bytes, and the limit is {self.server.max_bytes:,} (--max-bytes)")
            return None
        body = self.rfile.read(length)
        if len(body) < length:
            self.close_connection = True
            self._say("---", body, f"the sender stopped after {len(body):,} of {length:,} bytes. Nothing was kept")
            return None
        return body

    def _authorize(self) -> tuple[tuple | None, str]:
        header = self.headers.get("Authorization")
        if not header:
            return TOKEN_REQUIRED, "no token was sent. Enter one as the destination's Secret"
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "splunk" or not token.strip():
            return BAD_AUTHORIZATION, "the Authorization header is not `Splunk <token>`. Check the destination's type is Splunk"
        if not self.server.knows(token.strip()):
            fix = (
                f"Delete {self.server.folder.learned} to learn a new one"
                if self.server.learn
                else f"The one to enter as the destination's Secret is in {self.server.folder.token}"
            )
            return BAD_TOKEN, f"the token is not the one it accepts. {fix}"
        return None, ""

    def _refuse_path(self) -> None:
        self.close_connection = True  # the body, if any, stays unread
        self._send((404, 404, "The requested URL was not found on this server."))
        self._say(404, None, f"refused: {self.command} {_plain(self.path)}. The URL's path is {COLLECTOR[0]}")

    def _send_too_large(self, length: int, limit: int) -> None:
        self._write(413, "text/plain", f"Content-Length of {length} too large (maximum is {limit})\n".encode())

    def _send(self, reply: tuple, **more: object) -> None:
        status, code, text = reply
        self._write(status, "application/json", json.dumps({"text": text, "code": code, **more}).encode())

    def _write(self, status: int, kind: str, content: bytes) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(content)))
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(content)
        except OSError:
            self.close_connection = True  # the sender stopped waiting, which `slow` is for

    def _say(self, status: object, body: bytes | None, words: str) -> None:
        size = "" if body is None else f"{len(body):>9,} bytes  "
        print(f"{datetime.now():%H:%M:%S}  {status}  {size}{words}", flush=True)


def _summary(events: list[dict]) -> str:
    kinds = Counter(_plain(event.get("sourcetype") or "(no sourcetype)") for event in events)
    named = ", ".join(f"{count} {kind}" for kind, count in kinds.most_common(3))
    more = f" and {len(kinds) - 3} more kinds" if len(kinds) > 3 else ""
    return f"{_many(len(events), 'event')}: {named}{more}"


def run(options: argparse.Namespace) -> None:
    folder = Folder(options.folder)
    folder.make()
    if not folder.claim():
        raise Problem(f"A stand-in is already running with {folder.home}. Use that one, or give this one its own --folder.")
    folder.set_answer("ok", None)
    if not options.learn_token and not folder.token.exists():
        _write_private(folder.token, f"{uuid.uuid4()}\n")
    try:
        server = StandIn(
            (options.listen, options.port),
            folder,
            learn=options.learn_token,
            max_bytes=options.max_bytes,
            max_kept=options.max_mb * 1024 * 1024,
        )
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            raise Problem(
                f"Port {options.port} is already in use, perhaps by a real Splunk. "
                f"See which program has it with `lsof -nP -iTCP:{options.port} -sTCP:LISTEN`, or choose another with --port."
            ) from exc
        raise Problem(f"It cannot listen on {options.listen} port {options.port}: {exc.strerror}. Check --listen.") from exc
    port = server.server_address[1]
    print("Standing in for Splunk's HTTP Event Collector. This is not Splunk: it keeps events and searches nothing.\n")
    print("In LoonInspect: Settings > Destinations > Add destination, type Splunk, Transport security Allow HTTP (lab only)")
    print(f"  URL when LoonInspect runs in Docker Desktop   http://host.docker.internal:{port}{COLLECTOR[0]}")
    print(f"  URL when it runs on this computer             http://127.0.0.1:{port}{COLLECTOR[0]}")
    if options.learn_token:
        known = folder.learned.exists()
        print(
            f"  Secret  {'the token it learned before' if known else 'any: the first token that arrives is the one it keeps to'}"
        )
    else:
        print(f"  Secret  {folder.token.read_text(encoding='utf-8').strip()}")
    print(f"\nEvents are kept in {folder.events}")
    print("They are a fleet's real inventory if a real fleet sends them. Delete them with `clear`.")
    if options.listen not in ("127.0.0.1", "localhost"):
        print(f"\nWARNING: listening on {options.listen}. Other computers can reach it, and it speaks plain HTTP, so the token")
        print("and the inventory cross the network unencrypted. Use it on a network you trust, and stop it when you are done.")
    print("\nWaiting for requests. Control-C stops it.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


def answer(options: argparse.Namespace) -> None:
    folder = Folder(options.folder)
    if not folder.home.is_dir() or folder.claim():
        folder.release()
        raise Problem(f"No stand-in is running with {folder.home}, so there is nothing to change. Start one with `run` first.")
    if options.name == "ok":
        options.times = None
    folder.set_answer(options.name, options.times)
    until = "every request until you change it"
    if options.times:
        until = "the next request" if options.times == 1 else f"the next {options.times} requests"
    print(f"{options.name}: {ANSWERS[options.name]}. For {until}{', then accept again' if options.times else ''}.")


def show(options: argparse.Namespace) -> None:
    folder = Folder(options.folder)
    kinds: Counter = Counter()
    copies: Counter = Counter()
    hosts, sources, requests = set(), set(), set()
    first = last = None
    unread = 0
    try:
        with open(folder.events, encoding="utf-8", errors="surrogateescape") as file:
            for line in file:
                try:
                    row = json.loads(line)
                    event, received, request = row["hec"], row["received"], row["request"]
                    kinds[_plain(event.get("sourcetype") or "(no sourcetype)")] += 1
                except (ValueError, KeyError, TypeError, AttributeError):
                    unread += 1  # a request being written as this reads
                    continue
                copies[hashlib.sha256(json.dumps(event, sort_keys=True).encode()).digest()] += 1
                hosts.add(event.get("host"))
                sources.add(event.get("source"))
                requests.add((request, received))
                first, last = first or received, received
    except FileNotFoundError:
        pass
    total = sum(kinds.values())
    if not total:
        raise Problem(f"Nothing has arrived in {folder.home}. Press Test on the destination, and watch the window `run` is in.")
    print(f"{_many(total, 'event')} in {_many(len(requests), 'request')}, from {first} to {last}\n")
    for kind, count in kinds.most_common():
        print(f"{count:>9,}  {kind}")
    print(f"\nHosts    {len(hosts - {None}):,}")
    print(f"Sources  {', '.join(sorted(_plain(source) for source in sources - {None})) or 'none named'}")
    again = sum(count - 1 for count in copies.values())
    print(f"Repeats  {again:,}" + (" (a delivery whose answer was lost is sent again whole: at least once)" if again else ""))
    if unread:
        print(f"Unread   {unread:,} lines could not be read. If this stays, the file was changed by something else.")
    print(f"\nEach line of {folder.events} is one event.")


def clear(options: argparse.Namespace) -> None:
    folder = Folder(options.folder)
    try:
        size = folder.events.stat().st_size
        folder.events.unlink()
    except FileNotFoundError:
        print(f"Nothing to delete in {folder.home}.")
        return
    print(f"Deleted {folder.events} ({size:,} bytes). The token stays.")


def _count(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A stand-in for Splunk's HTTP Event Collector. Guide: docs/splunk-stand-in.md")
    commands = parser.add_subparsers(dest="command", required=True)
    everywhere = argparse.ArgumentParser(add_help=False)
    everywhere.add_argument("--folder", type=Path, default=HOME, help=f"where it keeps its files (default {HOME})")

    one = commands.add_parser("run", parents=[everywhere], help="listen for events until you stop it")
    one.add_argument("--port", type=int, default=8088, help="default 8088, Splunk's own")
    one.add_argument("--listen", default="127.0.0.1", metavar="ADDRESS", help="default 127.0.0.1: only this computer")
    one.add_argument("--learn-token", action="store_true", help="accept the first token that arrives, and only it from then on")
    one.add_argument("--max-bytes", type=_count, default=1_000_000, help="largest request, default 1000000 as on Splunk Cloud")
    one.add_argument("--max-mb", type=_count, default=1024, help="most it keeps before it answers busy, default 1024 MB")
    one.set_defaults(do=run)

    listed = "\n".join(f"  {name:<12} {words}" for name, words in ANSWERS.items())
    two = commands.add_parser(
        "answer",
        parents=[everywhere],
        help="choose how the running stand-in answers",
        epilog=listed,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    two.add_argument("name", choices=ANSWERS, metavar="ANSWER")
    two.add_argument("--times", type=_count, help="for this many requests, then accept again (default: until changed)")
    two.set_defaults(do=answer)

    commands.add_parser("show", parents=[everywhere], help="count what has arrived").set_defaults(do=show)
    commands.add_parser("clear", parents=[everywhere], help="delete the events it kept").set_defaults(do=clear)

    options = parser.parse_args(arguments)
    try:
        options.do(options)
    except Problem as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

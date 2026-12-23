"""The pause LoonInspect.app puts on new collection runs while a managed update waits for it (#1116).

An organization's update can only go in once the app has quit, and a sweep that starts while the
person is being asked would be ended by that quit. So the shell holds new runs first, lets the ones
in progress finish, and then asks. The hold is a lease in this process's memory: the shell renews it
every few seconds, and one that is not renewed runs out by itself, so a shell that is gone, or an
installer that never came back, cannot leave the schedule stopped. A restart of the server drops it.

Only `app.api.shell` sets it, for a caller with the shell's token, and so never on a container.
`app.core.runs.acquire` refuses a new run under it, except a webhook's, which Jamf sends once and
which takes seconds. A run let through just before is waited for (`settled`), so that the shell is
never told that nothing runs while one is being started. The minute tick and the standing orders'
worker look here before they claim anything, and a tick already under way hands back what it claimed
when the run is refused, so what fell due under a hold is still due when it ends, or when the app
opens again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Iterator

logger = logging.getLogger(__name__)

LEASE_SECONDS = 30.0
# An acquisition is a few statements. One that takes longer than this is not settled, and is said to be so.
SETTLE_SECONDS = 5.0

_until = 0.0
_starting = 0
_waiting: set[asyncio.Event] = set()


def hold() -> None:
    """Hold new collection runs for LEASE_SECONDS from now, or go on holding them."""
    global _until
    if not held():
        logger.info("new collection runs held: LoonInspect.app has a managed update waiting")
    _until = time.monotonic() + LEASE_SECONDS


def release() -> None:
    global _until
    if held():
        logger.info("new collection runs start again: LoonInspect.app ended the hold")
    _until = 0.0


def held() -> bool:
    global _until
    if _until and time.monotonic() >= _until:
        _until = 0.0
        logger.info("new collection runs start again: LoonInspect.app stopped renewing the hold")
    return _until > 0


@contextlib.contextmanager
def starting() -> Iterator[None]:
    """Around an acquisition that was let through, until its run is a committed row or is not one."""
    global _starting
    _starting += 1
    try:
        yield
    finally:
        _starting -= 1
        if not _starting:
            for settling in _waiting:
                settling.set()


async def settled() -> bool:
    """Wait for the acquisitions a hold came too late for. False when one is still under way."""
    if not _starting:
        return True
    settling = asyncio.Event()
    _waiting.add(settling)
    try:
        async with asyncio.timeout(SETTLE_SECONDS):
            await settling.wait()
        return True
    except TimeoutError:
        return False
    finally:
        _waiting.discard(settling)

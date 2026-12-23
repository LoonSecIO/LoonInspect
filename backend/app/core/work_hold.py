"""The pause LoonInspect.app puts on new collection runs while a managed update waits for it (#1116).

An organization's update can only go in once the app has quit, and a sweep that starts while the
person is being asked would be ended by that quit. So the shell holds new runs first, lets the ones
in progress finish, and then asks. The hold is a lease in this process's memory: the shell renews it
every few seconds, and one that is not renewed runs out by itself, so a shell that is gone, or an
installer that never came back, cannot leave the schedule stopped. A restart of the server drops it.

Only `app.api.shell` sets it, for a caller with the shell's token, and so never on a container.
`app.core.runs.acquire` refuses a new run under it, except a webhook's, which Jamf sends once and
which takes seconds. The minute tick and the standing orders' worker look at it before they claim
anything, so what fell due under a hold is still due when it ends, or when the app opens again.
"""

from __future__ import annotations

import time

LEASE_SECONDS = 30.0

_until = 0.0


def hold() -> None:
    """Hold new collection runs for LEASE_SECONDS from now, or go on holding them."""
    global _until
    _until = time.monotonic() + LEASE_SECONDS


def release() -> None:
    global _until
    _until = 0.0


def held() -> bool:
    return time.monotonic() < _until

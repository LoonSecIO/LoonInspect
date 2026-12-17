"""Share identical Patch Policy calculations and keep the workers separate from other request work."""

from __future__ import annotations

import asyncio
import sys
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from time import monotonic
from typing import Any, NamedTuple

from app.core import patch_policy_walk as walk

# The app list and individual comparisons use the same budget. A second reader of an
# existing job only waits for the result. A new calculation needs a free slot of its own.
WORKERS = 2
SECONDS = 30
reader: ContextVar[str | None] = ContextVar("patch_policy_reader", default=None)
_pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="patch-policy")
_lock = threading.Lock()
_Result = dict[str, Any] | tuple[str, str, dict[str, Any]]
_Calculate = Callable[[Callable[[], None]], dict[str, Any]]


class Unavailable(Exception):
    """A temporary condition, never a verdict on the data."""


class _Job(NamedTuple):
    owner: str | None
    deadline: float
    future: Future[_Result]


_jobs: dict[tuple[Cache, str], _Job] = {}


def _size(value: Any) -> int:
    """Charge the full tree of JSON values, conservatively counting shared objects each time."""
    size = sys.getsizeof(value)
    if isinstance(value, dict):
        size += sum(sys.getsizeof(k) + _size(v) for k, v in value.items())
    elif isinstance(value, list | tuple):
        size += sum(_size(v) for v in value)
    return size


class Cache:
    """Least recently used results bounded by size and count. Only the worker releases its slot."""

    def __init__(self, entries: int, budget: int):
        self.entries, self.budget = entries, budget
        self.values: OrderedDict[str, tuple[_Result, int]] = OrderedDict()
        self.used = 0

    def __len__(self) -> int:
        return len(self.values)

    def clear(self) -> None:
        with _lock:
            self.values.clear()
            self.used = 0

    async def read(self, key: str, compute: _Calculate) -> dict[str, Any]:
        with _lock:
            if key in self.values:
                self.values.move_to_end(key)
                return _answer(self.values[key][0])
            job = _jobs.get((self, key))
            if job is None:
                owner = reader.get()
                if len(_jobs) >= WORKERS or any(other.owner == owner for other in _jobs.values()):
                    raise Unavailable("Patch Policy is busy. Wait a few seconds and reload the page.")
                deadline = monotonic() + SECONDS
                job = _Job(owner, deadline, _pool.submit(self._run, key, compute, deadline))
                _jobs[self, key] = job

        # A cancelled browser request must never cancel a calculation another reader needs.
        # Observe exceptions even when the last waiter leaves before the worker finishes.
        remaining = job.deadline - monotonic()
        if remaining <= 0:
            raise Unavailable(_TOO_LONG)
        result = asyncio.wrap_future(job.future)
        result.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        try:
            async with asyncio.timeout(remaining):
                return _answer(await asyncio.shield(result))
        except TimeoutError:
            raise Unavailable(_TOO_LONG) from None

    def _run(self, key: str, compute: _Calculate, deadline: float) -> _Result:
        def check() -> None:
            if monotonic() >= deadline:
                raise Unavailable(_TOO_LONG)

        try:
            check()
            try:
                value: _Result = compute(check)
            except walk.WalkRefused as refused:
                # Only an input-dependent refusal can be reused. Keep its facts, never its frames.
                value = (refused.reason, refused.sentence, refused.detail)
            check()
            size = _size(value)
            check()
            if size <= self.budget:
                with _lock:
                    self.values[key] = (value, size)
                    self.used += size
                    while len(self.values) > self.entries or self.used > self.budget:
                        _, (_, discarded) = self.values.popitem(last=False)
                        self.used -= discarded
            return value
        finally:
            with _lock:
                del _jobs[self, key]


_TOO_LONG = "The Patch Policy calculation took too long. Reload once. If this repeats, see troubleshooting.md §33."


def _answer(value: _Result) -> dict[str, Any]:
    if isinstance(value, tuple):
        raise walk.WalkRefused(*value)
    return value

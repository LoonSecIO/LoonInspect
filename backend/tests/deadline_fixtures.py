"""Deadlines a test can spend at a point it chooses, in place of sleeping past them."""

import asyncio
from contextlib import suppress

import pytest


class Deadlines:
    """Every `asyncio.timeout()` and `asyncio.timeout_at()` opened while a test runs.

    A test that sleeps past a short budget also races the work before the sleep against
    that budget, and a loaded runner loses the race: the budget ends before the step the
    test meant to interrupt. `spend` removes the race. The budget is made far longer than
    the work can take, and the test moves it to its end at the step under test.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._opened: list[asyncio.Timeout] = []
        for opener in ("timeout", "timeout_at"):
            monkeypatch.setattr(asyncio, opener, self._recorded(getattr(asyncio, opener)))

    def _recorded(self, opener):
        def opening(*args, **kwargs) -> asyncio.Timeout:
            deadline = opener(*args, **kwargs)
            self._opened.append(deadline)
            return deadline

        return opening

    async def spend(self, seconds: float) -> None:
        """Let `seconds` pass for every running deadline, without waiting.

        Each one moves that much closer. One that is now due interrupts its task at this
        call, as a sleep of that length would have been interrupted. A deadline the test
        opens for itself with `asyncio.timeout()` moves too."""
        for deadline in self._opened:
            when = deadline.when()
            if when is not None:
                with suppress(RuntimeError):  # it has ended, or was never entered
                    deadline.reschedule(when - seconds)
        await asyncio.sleep(0)


@pytest.fixture
def deadlines(monkeypatch: pytest.MonkeyPatch) -> Deadlines:
    return Deadlines(monkeypatch)

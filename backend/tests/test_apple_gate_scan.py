"""Where a saved AI card is loaded to be sent, and that each place asks Apple's requirements (#1185).

Apple's three requirements are enforced where a call picks up its card: ``chosen_config`` for
the features that dial through it, the inventory-summary worker, and Check requirements itself.
That is a convention. A feature that loaded its card with ``get_config`` in place of
``chosen_config`` would send to an Apple card whose requirements are unmet, and every behaviour
test would still pass, because each of them enters through a route that keeps the convention.

This file makes the convention a list. The whole row, key and all, leaves
``app.core.ai_configs`` in the places written in ``LOADS`` and in no others, and each of them
asks ``app.core.apple_requirements`` in the same function. A new place is a line in ``LOADS``
naming the question it asks. A call to ``chosen_config`` needs no line and is the better answer.

No database and no network: the source is parsed, never run.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_APP = _BACKEND / "app"

# The two functions that return a whole saved card with its key decrypted.
_LOADERS = frozenset({"get_config", "first_config"})
# The row itself. Selected anywhere else, it is a third way to load a card.
_ROW = "AIProviderConfig"
_ROW_HOMES = frozenset({"app/core/ai_configs.py", "app/models/schema.py"})

# Where a whole card is loaded, and the question that function asks of app.core.apple_requirements.
LOADS = {
    # Every feature that takes its card from here is refused before its gate writes a row.
    ("app/api/changes_prompt.py", "chosen_config"): "refuse_unless_met",
    # The worker fails the job with its reason and dials nothing.
    ("app/summaries/service.py", "_work_one"): "judge",
    # Check requirements is the measurement: made-up words, and only for a Mac whose version and chip pass.
    ("app/api/ai.py", "check_apple_requirements"): "may_measure",
}


class _Scan(ast.NodeVisitor):
    """One module's uses of a loader and of the row, each with the function it is written in."""

    def __init__(self) -> None:
        self.functions: list[str] = []
        self.loads: list[tuple[str, str]] = []
        self.rows: list[tuple[str, int]] = []
        self.asked: dict[str, set[str]] = {}
        self._annotations: set[int] = set()

    @property
    def _where(self) -> str:
        return self.functions[0] if self.functions else "<module>"

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        arguments = node.args
        every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
        for noted in [node.returns, *(argument.annotation for argument in every if argument is not None)]:
            if noted is not None:
                self._annotations.update(id(part) for part in ast.walk(noted))
        self.functions.append(node.name)
        self.generic_visit(node)
        self.functions.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._annotations.update(id(part) for part in ast.walk(node.annotation))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            # Importing a loader by its name is no use of it. Under another name, or with `*`,
            # the uses below would not be seen, so the import itself is the finding.
            if alias.name in _LOADERS and alias.asname not in (None, alias.name):
                self.loads.append((f"<imported as {alias.asname}>", alias.name))
            if alias.name == "*" and (node.module or "").endswith("ai_configs"):
                self.loads.append(("<imported with *>", "*"))

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in _LOADERS:
            self.loads.append((self._where, node.id))
        if node.id == _ROW and id(node) not in self._annotations:
            self.rows.append((self._where, node.lineno))

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in _LOADERS:
            self.loads.append((self._where, node.attr))
        if node.attr == _ROW and id(node) not in self._annotations:
            self.rows.append((self._where, node.lineno))
        if isinstance(node.value, ast.Name) and node.value.id == "apple_requirements":
            self.asked.setdefault(self._where, set()).add(node.attr)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        # getattr(ai_configs, "get_config") loads a card as surely as the call does.
        if isinstance(node.value, str) and node.value in _LOADERS:
            self.loads.append((self._where, node.value))


def _scan(source: str) -> _Scan:
    scan = _Scan()
    scan.visit(ast.parse(source))
    return scan


def _modules() -> dict[str, _Scan]:
    found = {}
    for path in sorted(_APP.rglob("*.py")):
        found[path.relative_to(_BACKEND).as_posix()] = _scan(path.read_text(encoding="utf-8"))
    return found


def test_a_whole_saved_card_is_loaded_only_in_the_written_places() -> None:
    loads = {
        (module, function)
        for module, scan in _modules().items()
        if module != "app/core/ai_configs.py"
        for function, _ in scan.loads
    }
    assert loads == set(LOADS), (
        "A saved AI card is loaded with its key (get_config or first_config) somewhere this file does not list, or a "
        "listed place no longer loads one. A feature takes its card from chosen_config (app.api.changes_prompt), "
        "which refuses an Apple card whose three requirements are not met before anything is sent. If the new place "
        "cannot, add it to LOADS with the question it asks of app.core.apple_requirements. "
        f"Not listed: {sorted(loads - set(LOADS))}. Listed and not found: {sorted(set(LOADS) - loads)}."
    )


def test_each_place_that_loads_a_card_asks_the_requirements_in_the_same_function() -> None:
    modules = _modules()
    silent = [
        f"{module}:{function} (expected apple_requirements.{question})"
        for (module, function), question in LOADS.items()
        if question not in modules[module].asked.get(function, set())
    ]
    assert silent == [], (
        "A function that loads a saved AI card no longer asks Apple's three requirements, so an Apple card that fails "
        f"one could be sent a request: {silent}"
    )


def test_the_saved_card_row_is_selected_only_by_its_own_module() -> None:
    strays = {module: scan.rows for module, scan in _modules().items() if module not in _ROW_HOMES and scan.rows}
    assert strays == {}, (
        f"{_ROW} is used outside app/core/ai_configs.py as more than a type. A query on it loads a saved card past "
        "chosen_config and past Apple's three requirements. Read the card with saved_config (no key) or take it from "
        f"chosen_config: {strays}"
    )


def test_the_scan_finds_the_three_places_it_pins() -> None:
    """A scan that found nothing would pass the first test against an empty list. It is not empty."""
    modules = _modules()
    assert len(modules) > 100
    assert ("chosen_config", "get_config") in modules["app/api/changes_prompt.py"].loads
    assert ("_work_one", "get_config") in modules["app/summaries/service.py"].loads
    assert ("check_apple_requirements", "get_config") in modules["app/api/ai.py"].loads
    assert modules["app/api/changes_prompt.py"].rows == [], "the return annotation is a type, not a query"


@pytest.mark.parametrize(
    ("source", "found"),
    [
        # A feature that loads its own card: the case this file exists for.
        (
            "from app.core.ai_configs import get_config\n\n"
            "async def summarise(db, provider):\n    config = await get_config(db, provider)\n    return config\n",
            [("summarise", "get_config")],
        ),
        (
            "from app.core import ai_configs\n\nasync def ask(db):\n    return await ai_configs.first_config(db)\n",
            [("ask", "first_config")],
        ),
        # Inside a nested function or a method, the place is still the outer function's.
        (
            "from app.core.ai_configs import get_config\n\n"
            "async def outer(db, p):\n    async def inner():\n        return await get_config(db, p)\n    return await inner()\n",
            [("outer", "get_config")],
        ),
        # By another name, by a string, or at module level.
        ("from app.core.ai_configs import get_config as load\n", [("<imported as load>", "get_config")]),
        ("from app.core.ai_configs import *\n", [("<imported with *>", "*")]),
        ("from app.core import ai_configs\n\ndef f():\n    return getattr(ai_configs, 'get_config')\n", [("f", "get_config")]),
        ("from app.core.ai_configs import get_config\n\nload = get_config\n", [("<module>", "get_config")]),
        # What is not a load: the import by its own name, the listing, and the card without its key.
        ("from app.core.ai_configs import get_config, saved_config\n", []),
        ("from app.core.ai_configs import saved_config\n\nasync def read(db, p):\n    return await saved_config(db, p)\n", []),
    ],
)
def test_the_scan_catches_a_card_loaded_another_way(source: str, found: list[tuple[str, str]]) -> None:
    assert _scan(source).loads == found


_IMPORTED = "from app.models.schema import AIProviderConfig\n\n"


@pytest.mark.parametrize(
    ("source", "strays"),
    [
        (_IMPORTED + "async def f(db):\n    return await db.scalar(select(AIProviderConfig))\n", 1),
        ("from app.models import schema\n\nasync def f(db, key):\n    return await db.get(schema.AIProviderConfig, key)\n", 1),
        (_IMPORTED + "async def f(db) -> AIProviderConfig | None:\n    return None\n", 0),
        (_IMPORTED + "def f(config: AIProviderConfig) -> str:\n    return config.model\n", 0),
    ],
)
def test_the_scan_tells_a_query_on_the_row_from_a_type(source: str, strays: int) -> None:
    assert len(_scan(source).rows) == strays


def test_the_scan_notices_a_place_that_stops_asking() -> None:
    asks = (
        "async def chosen_config(db, requested):\n"
        "    config = await get_config(db, requested)\n"
        "    await apple_requirements.refuse_unless_met(card, config.verified_window)\n"
        "    return config\n"
    )
    assert _scan(asks).asked == {"chosen_config": {"refuse_unless_met"}}
    assert _scan(asks.replace("    await apple_requirements.refuse_unless_met(card, config.verified_window)\n", "")).asked == {}
    # Asked in another function of the same module is not asked here.
    elsewhere = asks.replace("    await apple_requirements", "    pass\n\nasync def other():\n    await apple_requirements")
    assert "chosen_config" not in _scan(elsewhere).asked

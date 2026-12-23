"""The AI layer's layer-wide rules, read from source (docs/ai-threat-model.md §6).

S1, S2 and S4 are what turn P5 ("model output crosses none of these lines") and P8 ("the
endpoint is hostile on the way back") from promises into mechanisms; S5 does the same for
P6's row, which names the model the wire carries (#739). They need no builder and no
model, so they guard every slot from the first one on. Source is parsed, not imported, in
the spirit of `tests/test_jamf_privileges.py`: the question is what the code contains, and
an import inside a function counts as much as one at the top of the file.

S3, the feature registry, is not here because it is not built. Pure; no database, no
network.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_APP = _ROOT / "backend" / "app"
_AI = _APP / "ai"
# The agent sits outside app/ai because it needs the database and the tools (app/agent/__init__.py).
# It asks a model all the same, so the one-door rule covers it.
_AGENT = _APP / "agent"
_FEATURES = _ROOT / "frontend" / "src" / "features"


def _rel(path: Path) -> str:
    return path.relative_to(_ROOT / "backend").as_posix()


def _python_files(*roots: Path) -> Iterator[Path]:
    for root in roots:
        yield from sorted(root.rglob("*.py")) if root.is_dir() else [root]


def _module_name(path: Path) -> str:
    parts = path.relative_to(_ROOT / "backend").with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def _from_module(node: ast.ImportFrom, path: Path) -> str:
    """The absolute module a `from … import` reads, relative imports resolved."""
    if not node.level:
        return node.module or ""
    package = _module_name(path).split(".")
    if path.name != "__init__.py":
        package = package[:-1]
    base = ".".join(package[: len(package) - node.level + 1])
    return f"{base}.{node.module}" if node.module else base


def _imports(path: Path) -> set[str]:
    """Every module a file imports, anywhere in it, as absolute dotted names. `from a.b
    import c` counts as both `a.b` and `a.b.c`, because `c` may be a module: `from app
    import ai` is an import of `app.ai`. `importlib.import_module("…")` with a literal
    counts too."""
    found: set[str] = set()
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = _from_module(node, path)
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in {"import_module", "__import__"} and isinstance(node.args[0].value, str):
                found.add(node.args[0].value)
    return found


def _within(names: Iterable[str], package: str) -> list[str]:
    return sorted(name for name in names if name == package or name.startswith(package + "."))


# --- S1. The import boundary ----------------------------------------------------------------

# The wire and the evidence: what observes a fleet, derives its changes and alerts, and
# sends it anywhere. None of it may reach a model, so none of it may import one.
_FENCED = [
    _APP / "mdm",
    _APP / "observations",
    _APP / "changes",
    _APP / "alerts",
    _APP / "core" / "outbox.py",
    _APP / "core" / "sharing.py",
]
# What the AI layer may never reach: the outbox and the exchange (so model output cannot
# ride a wire destination), and the ORM (so it cannot be written as if it were evidence).
_UNREACHABLE_FROM_AI = ("app.core.outbox", "app.core.sharing", "app.models")


def test_s1_nothing_that_observes_or_sends_the_fleet_imports_the_ai_layer() -> None:
    missing = [_rel(path) for path in _FENCED if not path.exists()]
    assert missing == [], f"S1 fences {missing}, which no longer exist; move the fence with the code, never drop it"

    offenders = {_rel(path): _within(_imports(path), "app.ai") for path in _python_files(*_FENCED)}
    offenders = {path: names for path, names in offenders.items() if names}
    assert offenders == {}, (
        "S1: the observation, change, alert and wire paths must not import app.ai, or model output has a "
        f"route onto the wire and into the evidence (docs/ai-threat-model.md P5): {offenders}"
    )


def test_s1_the_ai_layer_imports_neither_the_wire_nor_the_database() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _python_files(_AI):
        imported = _imports(path)
        names = [name for package in _UNREACHABLE_FROM_AI for name in _within(imported, package)]
        if names:
            offenders[_rel(path)] = names
    assert offenders == {}, (
        f"S1: app.ai must not import {', '.join(_UNREACHABLE_FROM_AI)}; a route that needs one of them does "
        f"the database or wire work itself and hands app.ai plain values: {offenders}"
    )


# The agent asks a model as app.ai does, and it reads the database and the tools, so the line is
# drawn for it in both directions (#1169): nothing that observes or sends the fleet imports it, and
# it imports neither the outbox nor the exchange. What a standing order finds is a row its author
# reads, never an event. The ORM is not barred: the agent reads and writes its own tables.
_UNREACHABLE_FROM_AGENT = ("app.core.outbox", "app.core.sharing")


def _importing_the_agent(paths: Iterable[Path]) -> dict[Path, list[str]]:
    found = {path: _within(_imports(path), "app.agent") for path in paths}
    return {path: names for path, names in found.items() if names}


def _reaching_the_wire(paths: Iterable[Path]) -> dict[Path, list[str]]:
    found = {path: [name for package in _UNREACHABLE_FROM_AGENT for name in _within(_imports(path), package)] for path in paths}
    return {path: names for path, names in found.items() if names}


def test_s1_nothing_that_observes_or_sends_the_fleet_imports_the_agent() -> None:
    offenders = {_rel(path): names for path, names in _importing_the_agent(_python_files(*_FENCED)).items()}
    assert offenders == {}, (
        "S1: the observation, change, alert and wire paths must not import app.agent, or what the agent read or "
        f"found has a route onto the wire and into the evidence (docs/ai-threat-model.md P5): {offenders}"
    )


def test_s1_the_agent_imports_neither_the_outbox_nor_the_exchange() -> None:
    files = list(_python_files(_AGENT))
    # Vacuity guard: the worker that runs standing orders is one of the files read.
    assert _AGENT / "worker.py" in files and _AGENT / "findings.py" in files, "S1 no longer reads the agent's package"
    offenders = {_rel(path): names for path, names in _reaching_the_wire(files).items()}
    assert offenders == {}, (
        f"S1: app.agent must not import {', '.join(_UNREACHABLE_FROM_AGENT)}; a run's answer or a standing order's "
        f"finding is stored for its author and sent nowhere: {offenders}"
    )


@pytest.mark.parametrize(
    "line",
    [
        "from app.agent import findings\n",
        "import app.agent.worker\n",
        "from app import agent\n",
        "from app.agent.orders import due\n",
    ],
)
def test_s1_a_fenced_module_that_imports_the_agent_is_caught(tmp_path: Path, line: str) -> None:
    path = tmp_path / "deliver.py"
    path.write_text("import json\n" + line)
    assert _importing_the_agent([path]) == {path: _within(_imports(path), "app.agent")} != {}
    path.write_text("import json\nfrom app.agentic import loop\n")  # a neighbour's name is not the package
    assert _importing_the_agent([path]) == {}


@pytest.mark.parametrize(
    "line",
    [
        "from app.core.outbox import enqueue\n",
        "import app.core.outbox\n",
        "from app.core import sharing\n",
        "from app.core.sharing import get_or_create_settings\n",
        'importlib.import_module("app.core.sharing")\n',
    ],
)
def test_s1_an_agent_module_that_imports_the_outbox_or_the_exchange_is_caught(tmp_path: Path, line: str) -> None:
    path = tmp_path / "worker.py"
    path.write_text("import importlib\nfrom app.agent import findings\n" + line)
    assert list(_reaching_the_wire([path])) == [path]
    path.write_text("import importlib\nfrom app.agent import findings\nfrom app.core import audit\n")
    assert _reaching_the_wire([path]) == {}


# Who may touch the sensitive-text store (#976), by module: everything else is fenced, wherever its
# author puts the file. A collector writes and never reads, since the first one lives in a file that
# builds wire events. #987 registers the evidence reader; #977 owns the collector.
_SENSITIVE_TEXT_STORE = "app.core.sensitive_text"
_SENSITIVE_TEXT_WRITERS: frozenset[str] = frozenset({"app.mdm.definition_script"})
_SENSITIVE_TEXT_READERS: frozenset[str] = frozenset({"app.core.explain_attribute", "app.api.attributes"})


def _sensitive_text_breaches(path: Path, module: str, writers: frozenset[str], readers: frozenset[str]) -> list[str]:
    """What one file does with the store beyond its registration. A name counts wherever it is imported
    from and whatever it is imported as, and wherever it is mentioned; `getattr` by string is not seen."""
    imports = _imports(path)
    named = {name.rpartition(".")[2] for name in imports}
    named |= {getattr(node, "attr", None) or getattr(node, "id", None) for node in ast.walk(_parse(path))}
    breaches = []
    if module not in writers | readers and _within(imports, _SENSITIVE_TEXT_STORE):
        breaches.append("imports the store")
    if module not in readers and "read_current_text" in named:
        breaches.append("reads plaintext")
    if "SensitiveText" in named:
        breaches.append("names the model")
    return breaches


def test_sensitive_text_reader_and_model_do_not_enter_the_wire_or_exports() -> None:
    for path in _python_files(_APP):
        module = _module_name(path)
        if module in {_SENSITIVE_TEXT_STORE, "app.models.schema"}:
            continue
        assert not _sensitive_text_breaches(path, module, _SENSITIVE_TEXT_WRITERS, _SENSITIVE_TEXT_READERS), _rel(path)


@pytest.mark.parametrize(
    ("role", "source", "breaches"),
    [
        ("writer", "from app.core.sensitive_text import replace_current_text\n", []),
        ("nobody", "from app.core.sensitive_text import replace_current_text\n", ["imports the store"]),
        ("writer", "from app.core.sensitive_text import read_current_text as peek\n", ["reads plaintext"]),
        ("writer", "from app.core import sensitive_text\nsensitive_text.read_current_text\n", ["reads plaintext"]),
        ("nobody", "from app.explain.facts import read_current_text as peek\n", ["reads plaintext"]),
        ("reader", "from app.core.sensitive_text import read_current_text\n", []),
        ("reader", "from app.models import schema\nschema.SensitiveText\n", ["names the model"]),
        ("writer", "from app.core.sensitive_text import SensitiveText as Row\n", ["names the model"]),
    ],
)
def test_a_collector_may_write_sensitive_text_and_only_a_reader_may_read_it(
    tmp_path: Path, role: str, source: str, breaches: list[str]
) -> None:
    path = tmp_path / "consumer.py"
    path.write_text(source)
    writers, readers = (frozenset({"app.consumer"} if role == wanted else ()) for wanted in ("writer", "reader"))
    assert _sensitive_text_breaches(path, "app.consumer", writers, readers) == breaches


# --- S2. One door ------------------------------------------------------------------------------

# A client, or one of httpx's one-shot helpers, which build a client inside.
_HTTPX_DOORS = {"AsyncClient", "Client", "get", "post", "put", "patch", "delete", "head", "options", "request", "stream"}
# Any other HTTP stack under app/ai would be a second door with none of the bounds.
_OTHER_HTTP = ("urllib.request", "http.client", "aiohttp", "requests", "urllib3", "httpcore", "pycurl")
# The adapter's calls that dial an endpoint.
_EGRESS = {"complete", "complete_with_tools", "list_models", "pinned_window"}


def test_explain_evidence_imports_neither_the_wire_nor_a_model_client() -> None:
    imports = _imports(_AI / "explain_evidence.py")
    for package in (*_UNREACHABLE_FROM_AI, "app.core.wire", "app.ai.adapters", "httpx", *_OTHER_HTTP):
        assert not _within(imports, package), package


def _httpx_doors(path: Path) -> list[tuple[str, int]]:
    """(enclosing function, line) of every httpx client or one-shot request a file makes."""
    tree = _parse(path)
    module_names: set[str] = set()
    direct: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            module_names.update(alias.asname or alias.name for alias in node.names if alias.name == "httpx")
        elif isinstance(node, ast.ImportFrom) and node.module == "httpx":
            direct.update(alias.asname or alias.name for alias in node.names if alias.name in _HTTPX_DOORS)

    sites: list[tuple[str, int]] = []

    def visit(node: ast.AST, function: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Call):
                func = child.func
                via_module = (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id in module_names
                    and func.attr in _HTTPX_DOORS
                )
                if via_module or (isinstance(func, ast.Name) and func.id in direct):
                    sites.append((function, child.lineno))
            inner = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else function
            visit(child, inner)

    visit(tree, "<module>")
    return sites


def test_s2_the_only_http_client_in_the_ai_layer_is_the_adapters_bounded_door() -> None:
    scanned = list(_python_files(_AI, _AGENT))
    assert _AGENT / "run.py" in scanned, "S2's scan no longer finds the agent's run"
    doors = {(_rel(path), function) for path in scanned for function, _ in _httpx_doors(path)}
    assert doors == {("app/ai/adapters.py", "_request")}, (
        "S2: every model call goes through adapters._request, the one place with the wall clock, the size "
        f"cap, no redirects and two calls in flight; another client here has none of them: {sorted(doors)}"
    )
    others: dict[str, list[str]] = {}
    for path in scanned:
        imported = _imports(path)
        names = [name for lib in _OTHER_HTTP for name in _within(imported, lib)]
        if names:
            others[_rel(path)] = names
    assert others == {}, f"S2: a second HTTP stack under app/ai or app/agent is a second door: {others}"


def _dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return f"{head}.{node.attr}" if head else None
    return None


def _uses_the_adapter(path: Path) -> bool:
    """Whether a module reaches `complete` or `list_models` of `app.ai.adapters`, by name
    or through the module. A reference counts as much as a call: `ask = complete` is
    still a call to the endpoint, one line later."""
    tree = _parse(path)
    bound: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = _from_module(node, path)
            if module == "app.ai.adapters":
                bound.update(alias.asname or alias.name for alias in node.names if alias.name in _EGRESS)
            elif module == "app.ai":
                modules.update(alias.asname or alias.name for alias in node.names if alias.name == "adapters")
        elif isinstance(node, ast.Import):
            modules.update(alias.asname or alias.name for alias in node.names if alias.name == "app.ai.adapters")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in bound:
            return True
        if isinstance(node, ast.Attribute) and node.attr in _EGRESS and _dotted(node.value) in modules:
            return True
    return False


def _asks_the_gate(path: Path) -> bool:
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Call):
            func = node.func
            if (isinstance(func, ast.Name) and func.id == "require_ai") or (
                isinstance(func, ast.Attribute) and func.attr == "require_ai"
            ):
                return True
    return False


def _ungated(paths: Iterable[Path]) -> list[Path]:
    """The modules that reach one of the adapter's dialling calls and never call `require_ai`."""
    return [path for path in paths if _uses_the_adapter(path) and not _asks_the_gate(path)]


def test_s2_every_module_that_dials_a_model_asks_the_gate() -> None:
    callers = [path for path in _python_files(_APP) if path != _AI / "adapters.py" and _uses_the_adapter(path)]
    # Vacuity guard: the test box is a caller today, so a scan that finds none is broken.
    assert "app/api/ai.py" in {_rel(path) for path in callers}, "S2's scan no longer finds app/api/ai.py's calls"

    ungated = [_rel(path) for path in _ungated(callers)]
    assert ungated == [], (
        "S2: a module that calls the adapter's complete(, complete_with_tools(, list_models( or pinned_window( must "
        f"also call require_ai( — the flag, the consent and the share-log row come before the first byte (P6): {ungated}"
    )


@pytest.mark.parametrize(
    "use",
    [
        "from app.ai.adapters import complete_with_tools\n\nasync def step(req):\n    await complete_with_tools(req)\n",
        "from app.ai import adapters\n\nask = adapters.complete_with_tools\n",
    ],
)
def test_s2_a_module_that_uses_the_tool_call_without_asking_the_gate_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, use: str
) -> None:
    path = tmp_path / "loop.py"
    path.write_text(use)
    assert _ungated([path]) == [path]
    # It is the name in _EGRESS that catches it: without it the scan would pass this module.
    with monkeypatch.context() as blind:
        blind.setitem(globals(), "_EGRESS", _EGRESS - {"complete_with_tools"})
        assert _ungated([path]) == []
    path.write_text(use + "\nasync def gate(db):\n    await require_ai(db)\n")
    assert _ungated([path]) == []


# --- S4. Text only, in the frontend ----------------------------------------------------------


# Where model text is shown: the AI settings area, and each slot's bar with the page that
# hosts it — slot 1 on Changes, slot 2's AI lever on Vulnerabilities (#534). Globbed, so the
# files are covered from the day they exist.
def _rendering_files() -> list[Path]:
    files = [path for area in ("ai", "explain") for path in (_FEATURES / area).rglob("*") if path.suffix in {".ts", ".tsx"}]
    for folder, page in ((_FEATURES / "changes", "ChangesPage.tsx"), (_FEATURES / "vulnerabilities", "VulnerabilitiesPage.tsx")):
        for pattern in ("[Pp]rompt*.ts", "[Pp]rompt*.tsx", "SearchBox.tsx", page):
            files.extend(folder.glob(pattern))
    files.append(_FEATURES / "system" / "DataSharingPage.tsx")
    files.append(_FEATURES / "fleetCatalog" / "FleetBriefing.tsx")  # The migration briefing (#911): codes the page words.
    files.append(_FEATURES / "devices" / "DeviceHistoryCard.tsx")  # The inventory summary sentence (#594).
    # Patch-plan research (#1143): the reply's model name on the plan page, and the steps its codes mark.
    files.extend(_FEATURES / "catalog" / name for name in ("PatchPlanWorkspace.tsx", "PatchRecommendations.tsx"))
    return sorted(set(files))


# (what it is, how it looks in code). Any of these turns a model's text into markup.
_RENDERERS = [
    ("dangerouslySetInnerHTML", re.compile(r"dangerouslySetInnerHTML")),
    (".innerHTML / .outerHTML", re.compile(r"\.(?:inner|outer)HTML\b")),
    ("insertAdjacentHTML", re.compile(r"insertAdjacentHTML")),
    ("react-markdown", re.compile(r"react-markdown")),
    ("marked(", re.compile(r"\bmarked\s*\(")),
    ("markdown-it", re.compile(r"markdown-it")),
    ("DOMPurify", re.compile(r"dompurify", re.I)),
    (
        "a markdown or HTML renderer package",
        re.compile(r"""(?:from|import)\s*\(?\s*["'][^"']*(?:markdown|marked|remark|rehype|showdown|html-react-parser)"""),
    ),
]

_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
# `//` after whitespace or punctuation only, so `https://` inside a string is left alone.
_LINE_COMMENT = re.compile(r"(^|[\s;,{}()])//.*$", re.M)


def _code(text: str) -> str:
    """The file with its comments blanked, line numbers kept: a comment that says "never
    dangerouslySetInnerHTML" is the rule being followed, not broken."""
    text = _BLOCK_COMMENT.sub(lambda match: "\n" * match.group(0).count("\n"), text)
    return _LINE_COMMENT.sub(lambda match: match.group(1), text)


def test_s4_model_text_is_rendered_as_text_never_as_markup() -> None:
    files = _rendering_files()
    assert any(path.parent.name == "ai" for path in files), "S4's scan no longer finds frontend/src/features/ai"

    assert _FEATURES / "explain" / "ExplainPanel.tsx" in files
    offences: dict[str, list[str]] = {}
    for path in files:
        for number, line in enumerate(_code(path.read_text()).splitlines(), start=1):
            for what, pattern in _RENDERERS:
                if pattern.search(line):
                    offences.setdefault(path.relative_to(_ROOT).as_posix(), []).append(f"{number}: {what}")
    assert offences == {}, (
        f"S4: model text renders as plain text, escaped, never markdown, HTML or a link (docs/ai-threat-model.md P4): {offences}"
    )


def test_s4_the_scan_sees_through_comments_but_not_past_code() -> None:
    """The comment stripper is what keeps S4 from failing on its own rule written down,
    so it is pinned both ways."""
    source = 'const a = 1; // never dangerouslySetInnerHTML\n/* no react-markdown */\nel.innerHTML = t; // "x"\n'
    code = _code(source)
    assert "dangerouslySetInnerHTML" not in code
    assert "react-markdown" not in code
    assert ".innerHTML" in code
    assert _code('const u = "https://example.com";') == 'const u = "https://example.com";'


# --- S5. The row names the model the wire carries (#739) -------------------------------------

# The callers that send fleet data today. A scan that misses one of them is broken.
_GATED = {
    "app/agent/run.py",
    "app/api/ai.py",
    "app/api/changes_prompt.py",
    "app/api/exclusion_ranking.py",
    "app/api/patch_policy_rules.py",
    "app/api/vulnerabilities_prompt.py",
    "app/core/patch_plan_research.py",
    "app/summaries/service.py",
}


def _own_calls(node: ast.AST, name: str) -> Iterator[ast.Call]:
    """Calls to `name` (bare or as an attribute) in a function's own body, not in one nested in it."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        if isinstance(child, ast.Call) and name in {getattr(child.func, "id", None), getattr(child.func, "attr", None)}:
            yield child
        yield from _own_calls(child, name)


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((keyword.value for keyword in call.keywords if keyword.arg == name), None)


# What puts a model's name on the wire: one prompt, or a conversation with tools (#1169).
_REQUESTS = ("CompletionRequest", "ToolsRequest")
_Function = ast.FunctionDef | ast.AsyncFunctionDef


def _functions(node: ast.AST, encloser: _Function | None = None) -> Iterator[tuple[_Function, _Function | None]]:
    """Every function in a tree, each with the function it is written directly inside, if any."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _Function):
            yield child, encloser
            yield from _functions(child, child)
        else:
            yield from _functions(child, encloser)


def _sent_models(function: _Function) -> list[ast.expr | None]:
    return [_keyword(request, "model") for name in _REQUESTS for request in _own_calls(function, name)]


def _is_the_doors_before_send(function: _Function, encloser: _Function | None) -> bool:
    """Whether the function it is written directly inside hands this one, by its bare name, to
    `complete_with_tools` as `before_send=`."""
    if encloser is None:
        return False
    passed = (_keyword(door, "before_send") for door in _own_calls(encloser, "complete_with_tools"))
    return any(isinstance(value, ast.Name) and value.id == function.name for value in passed)


def _unnamed_models(tree: ast.Module) -> tuple[int, list[str]]:
    """How many gate calls name `fields=`, and (by line) each whose `model=` is missing, empty, or not
    the expression every `CompletionRequest(` or `ToolsRequest(` in the same function puts on the wire.

    One gate is read against another function's request: the gate in the function its encloser
    hands to `complete_with_tools` as `before_send=`. The door awaits that function once the call
    holds its slot, and it cannot build or change the request: the request is its encloser's. A
    gate in any other nested function is judged by its own function, as before."""
    named, offences = 0, []
    for function, encloser in _functions(tree):
        for gate in _own_calls(function, "require_ai"):
            if _keyword(gate, "fields") is None:
                continue
            named += 1
            model = _keyword(gate, "model")
            sent = _sent_models(function)
            if not sent and _is_the_doors_before_send(function, encloser):
                sent = _sent_models(encloser)
            if model is None or (isinstance(model, ast.Constant) and not model.value):
                offences.append(f"{gate.lineno}: fields and no model")
            elif not sent or any(wire is None or ast.dump(wire) != ast.dump(model) for wire in sent):
                offences.append(f"{gate.lineno}: model={ast.unparse(model)} is not what the request sends")
    return named, offences


def test_s5_a_row_that_names_fields_names_the_model_the_wire_carries() -> None:
    found: set[str] = set()
    offences: dict[str, list[str]] = {}
    for path in _python_files(_APP):
        named, wrong = _unnamed_models(_parse(path))
        if named:
            found.add(_rel(path))
        if wrong:
            offences[_rel(path)] = wrong
    assert found >= _GATED, f"S5's scan no longer finds {sorted(_GATED - found)}"
    assert offences == {}, (
        "S5: a require_ai( naming fields= passes model=, the expression its CompletionRequest( or ToolsRequest( sends — "
        f"an origin alone cannot tell `system` on the Mac from `pcc` on Apple's servers (docs/ai-threat-model.md P6): {offences}"
    )


def test_s5_the_scan_catches_a_missing_model_and_one_the_wire_does_not_carry() -> None:
    source = """
async def missing(db):
    await require_ai(db, feature="f", destination="d", fields=["a"])
    CompletionRequest(model=config.model)

async def replied(db):
    await gate.require_ai(db, feature="f", destination="d", fields=["a"], model=result.model)
    CompletionRequest(model=config.model)

async def asked(db):
    await require_ai(db, feature="f", destination="d", fields=["a"], model=config.model)
    CompletionRequest(model=config.model)

async def listing(db):
    await require_ai(db, feature="f", destination="d", carries_no_fleet_data=True)
"""
    named, offences = _unnamed_models(ast.parse(source))
    assert named == 3
    assert [offence.split(":")[0] for offence in offences] == ["3", "7"]


def test_s5_a_tool_calling_request_names_its_model_the_same_way() -> None:
    source = """
async def asked(db):
    await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    ToolsRequest(model=target.model)

async def other(db):
    await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    ToolsRequest(model=config.model)

async def either(db):
    await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    ToolsRequest(model=target.model)
    CompletionRequest(model=config.model)
"""
    named, offences = _unnamed_models(ast.parse(source))
    assert named == 3
    assert [offence.split(":")[0] for offence in offences] == ["7", "11"]


def test_s5_a_gate_inside_before_send_is_read_against_the_function_that_builds_the_request() -> None:
    source = """
async def asked(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await complete_with_tools(wire, request, before_send=before_send)

async def other(db):
    request = ToolsRequest(model=config.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await complete_with_tools(wire, request, before_send=before_send)

async def none(db):
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await complete_with_tools(wire, request, before_send=before_send)

async def too_far(db):
    request = ToolsRequest(model=target.model)
    async def middle():
        async def before_send():
            await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
        await complete_with_tools(wire, request, before_send=before_send)

async def its_own(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
        CompletionRequest(model=config.model)
    await complete_with_tools(wire, request, before_send=before_send)

async def unnamed(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"])
    await adapters.complete_with_tools(wire, request, before_send=before_send)

async def by_another_name(db):
    request = ToolsRequest(model=target.model)
    async def gate():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await adapters.complete_with_tools(wire, request, before_send=gate)
"""
    named, offences = _unnamed_models(ast.parse(source))
    assert named == 7
    # `asked` and `by_another_name` pass. A nested gate with a request of its own is judged by that one.
    assert [offence.split(":")[0] for offence in offences] == ["11", "16", "23", "29", "36"]


def test_s5_a_nested_gate_that_is_not_the_doors_before_send_is_still_an_offence() -> None:
    source = """
async def never_passed(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await complete_with_tools(wire, request)

async def another_one_passed(db):
    request = ToolsRequest(model=target.model)
    async def gate():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    async def before_send():
        pass
    await complete_with_tools(wire, request, before_send=before_send)

async def under_another_keyword(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await complete_with_tools(wire, request, prepare_body=before_send)

async def by_position(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await complete_with_tools(wire, request, before_send)

async def to_another_call(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await something_else(wire, request, before_send=before_send)

async def wrapped(db):
    request = ToolsRequest(model=target.model)
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await complete_with_tools(wire, request, before_send=partial(before_send))

async def a_helper(db):
    request = ToolsRequest(model=target.model)
    def helper():
        return require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    await helper()

def passed_from_outside(db):
    async def before_send():
        await require_ai(db, feature="f", destination="d", fields=["a"], model=target.model)
    return before_send

async def its_caller(db):
    request = ToolsRequest(model=target.model)
    before_send = passed_from_outside(db)
    await complete_with_tools(wire, request, before_send=before_send)
"""
    named, offences = _unnamed_models(ast.parse(source))
    assert named == 8
    assert [offence.split(":")[0] for offence in offences] == ["5", "11", "19", "25", "31", "37", "43", "48"]
    assert all("is not what the request sends" in offence for offence in offences)


def test_s5_reads_the_agents_run_through_its_before_send() -> None:
    tree = _parse(_AGENT / "run.py")
    gates = [
        (function.name, encloser.name if encloser else None)
        for function, encloser in _functions(tree)
        for gate in _own_calls(function, "require_ai")
        if _keyword(gate, "fields") is not None
    ]
    assert gates == [("before_send", "_ask")], "the run's one share-log row is written inside the door's before_send"
    assert _unnamed_models(tree) == (1, [])

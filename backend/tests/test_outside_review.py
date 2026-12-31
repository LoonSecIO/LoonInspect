"""PR-11's outside review check, .github/scripts/check_outside_review.py: planted pull requests, and the list against the tree."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "check_outside_review.py"
SPEC = importlib.util.spec_from_file_location("check_outside_review", SCRIPT)
review = sys.modules["check_outside_review"] = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)


def _tracked() -> list[str] | None:
    """The tracked files, or None where there is no git or no checkout to ask."""
    if not shutil.which("git"):
        return None
    try:
        return review.tracked_files()
    except (OSError, subprocess.CalledProcessError):
        return None


TRACKED = _tracked()
in_a_checkout = pytest.mark.skipif(TRACKED is None, reason="lists the tracked files with git")

HERE, FORK = "LoonSecIO/LoonInspect", "someone/LoonInspect"
HEAD, EARLIER, BASE = "a" * 40, "b" * 40, "c" * 40
OWNER = {"login": "PazDak", "id": 18309415}
STRANGER = {"login": "someone", "id": 7}
CONTROL = review.read_control()
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "outside-review.yml"
SERVER = "the server"
SETTINGS = "the checks and the repository's settings"
ODD_NAMES = "a file name with a control character in it"
MAC = "the Mac app, its build, signing and update feed"


def _event(head_repo: str | None = FORK, head: str = HEAD, author: dict = STRANGER, base_sha: str = BASE) -> dict:
    return {
        "pull_request": {
            "number": 1375,
            "user": author,
            "head": {"sha": head, "repo": {"full_name": head_repo} if head_repo else None},
            "base": {"ref": "main", "sha": base_sha, "repo": {"full_name": HERE}},
        }
    }


def _file(name: str, was: str | None = None, status: str | None = None) -> dict:
    """A changed file as GitHub lists one: the earlier name is there only for a file that had one."""
    row = {"filename": name, "status": status or ("renamed" if was else "modified")}
    return {**row, "previous_filename": was} if was else row


def _review(state: str | None, commit: str | None = HEAD, user: object = OWNER) -> dict:
    return {"state": state, "commit_id": commit, "user": user}


@pytest.fixture
def github(monkeypatch):
    """What GitHub would answer, held in a dict a test fills in.

    `gone` names a read that fails. `pulls` is the pull request as its two reads find it, before the files and after the
    reviews; a test changes one of the two to plant a pull request that moved in between.
    """
    said = {"files": [], "reviews": [], "pulls": [{}, {}], "gone": None, "asked": []}

    def read_pull(repo, number):
        said["asked"].append("pull")
        nth = min(said["asked"].count("pull"), 2) - 1
        return {"head": HEAD, "base": "main", "base_sha": BASE, "changed_files": len(said["files"]), **said["pulls"][nth]}

    def read(kind):
        def reader(repo, number):
            said["asked"].append(kind)
            if said["gone"] == kind:
                raise review.Unreadable("GitHub's API refused the read (HTTP 502)")
            return said[kind]

        return reader

    monkeypatch.setattr(review, "read_pull", read_pull)
    monkeypatch.setattr(review, "read_files", read("files"))
    monkeypatch.setattr(review, "read_reviews", read("reviews"))
    monkeypatch.setenv("GITHUB_RUN_ID", "4242")
    return said


def _refused(capsys) -> str:
    """The one annotation of a run that did not pass."""
    (said,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::error title=Outside review::")]
    return said


# ---- the register and the tree ---------------------------------------------------------


@in_a_checkout
def test_every_line_of_the_list_names_something_in_the_tree():
    """A rename that leaves a line behind would have the check say nothing where it should speak; this is where it is caught."""
    assert review.register_problems(CONTROL, TRACKED) == []
    listed = sum(1 for path in TRACKED if review.group_of(CONTROL, path))
    assert 0 < listed < len(TRACKED) / 2  # a list of where to look, not most of the repository


def test_a_line_the_tree_no_longer_backs_is_reported():
    control = {
        "paths": [
            {"group": "g", "patterns": [r"^gone/"], "files": ["also/gone.py", "kept.py"], "absent": [r"^\.claude/"]},
        ]
    }
    assert review.register_problems(control, ["kept.py", ".claude/settings.json"]) == [
        "group `g`: pattern `^gone/` matches no tracked file",
        "group `g`: `also/gone.py` is not a tracked file",
        "group `g`: `^\\.claude/` is under `absent` and .claude/settings.json is tracked; move the line to `patterns`",
    ]


def _git_lists(monkeypatch, *names: bytes) -> None:
    """Plant what `git ls-files -z` writes: names as bytes, each ended by a NUL."""

    def listing(command, **how):
        assert command == ["git", "ls-files", "-z"] and "text" not in how and "encoding" not in how  # bytes, never decoded whole
        return SimpleNamespace(stdout=b"".join(name + b"\0" for name in names))

    monkeypatch.setattr(review.subprocess, "run", listing)


def test_a_tracked_name_in_a_report_on_the_list_is_printed_as_one_plain_line(monkeypatch, capsys):
    """A tracked file's name is whatever its committer typed, and the self-test prints it; it is shown as a changed file's is."""
    hostile = ".claude/x\n::error::forged ##[add-mask]y"
    control = {"paths": [{"group": "g", "absent": [r"^\.claude/"]}]}
    (line,) = review.register_problems(control, [hostile])
    assert "\n" not in line and "::" not in line and "##" not in line and "is tracked; move the line" in line

    _git_lists(monkeypatch, b"kept.py", hostile.encode())
    monkeypatch.setattr(review, "read_control", lambda: control)
    monkeypatch.setattr(review, "policy_problem", lambda control, path=None: None)  # this test plants a list, not its copy
    assert review.self_test() == 1
    (printed,) = capsys.readouterr().out.splitlines()
    assert printed.startswith("self-test: group `g`:") and "::" not in printed and "##" not in printed


def test_a_tracked_name_that_is_not_utf8_is_listed_and_printed_like_any_other(monkeypatch, capsys):
    """Git keeps a name as bytes. One that is not UTF-8 must not stop the self-test, or this module from being collected."""
    latin1, forged = b"docs/caf\xe9.md", b".claude/\xff\n::error::forged"
    _git_lists(monkeypatch, b"kept.py", latin1, forged)
    names = review.tracked_files()
    assert len(names) == 3 and [os.fsencode(name) for name in names] == [b"kept.py", latin1, forged]
    assert all(review._show(name).isascii() and review._show(name).isprintable() for name in names)

    control = {"id": "PR-11", "paths": [{"group": "g", "patterns": [r"^kept\.py$"], "absent": [r"^\.claude/"]}]}
    monkeypatch.setattr(review, "read_control", lambda: control)
    monkeypatch.setattr(review, "policy_problem", lambda control, path=None: None)
    assert review.self_test() == 1
    (printed,) = capsys.readouterr().out.splitlines()
    assert printed.startswith("self-test: group `g`: `^\\.claude/` is under `absent` and .claude/")
    assert printed.isascii() and "::" not in printed
    assert review.group_of(control, names[1]) is None and review.group_of(control, names[2]) == "g"


def test_the_self_test_says_so_when_git_cannot_list_the_tree(monkeypatch, capsys):
    def no_git(command, **_):
        raise subprocess.CalledProcessError(128, command)

    monkeypatch.setattr(review.subprocess, "run", no_git)
    assert review.self_test() == 1
    assert capsys.readouterr().out == "self-test: the tracked files could not be listed with git (CalledProcessError)\n"


# Server modules, each on its own line. The folder is what lists them, so none of them depends on what it is called.
NAMED = [
    # each settles for itself who may call it
    "backend/app/api/mcp.py",
    "backend/app/api/agent.py",
    "backend/app/api/destinations.py",
    "backend/app/mcp/tools.py",
    "backend/app/api/applications.py",
    "backend/app/api/catalog.py",
    "backend/app/api/fleet_migration.py",
    # each holds a credential or opens a connection outward: both vendors, the model providers, and delivery
    "backend/app/mdm/jamf/client.py",
    "backend/app/mdm/jamf/sign_in.py",
    "backend/app/mdm/addigy/client.py",
    "backend/app/api/connections.py",
    "backend/app/api/ai.py",
    "backend/app/core/ai_configs.py",
    "backend/app/ai/adapters.py",
    "backend/app/core/outbox.py",
    # and ones whose names do say what they guard, or that start the server
    "backend/app/main.py",
    "backend/app/serve.py",
    "backend/app/api/accounts.py",
    "backend/app/api/shell.py",
    "backend/app/api/webhooks.py",
    "backend/app/core/config.py",
    "backend/app/core/egress.py",
    "backend/app/core/tenancy.py",
    "backend/app/mdm/credentials.py",
    "backend/app/mcp/server.py",
]


@pytest.mark.parametrize("path", NAMED)
def test_a_server_module_is_listed_whatever_its_name(path):
    assert review.group_of(CONTROL, path) == SERVER


@pytest.mark.parametrize(
    "path",
    [
        # Python imports a folder of this name in place of the module beside it
        "backend/app/core/auth/__init__.py",
        "backend/app/core/permissions/__init__.py",
        "backend/app/core/egress/__init__.py",
        "backend/app/core/config/__init__.py",
        "backend/app/core/config/loader.py",
        # and a compiled module before the source
        "backend/app/core/config.cpython-313-x86_64-linux-gnu.so",
        "backend/app/api/accounts/__init__.py",
        "backend/app/a_new_package/__init__.py",
    ],
)
def test_a_file_added_beside_a_server_module_is_listed_with_it(path):
    assert review.group_of(CONTROL, path) == SERVER


@pytest.mark.parametrize(
    ("path", "listed"),
    [
        (".github/workflows/ci.yml", True),
        (".github/scripts/check_policy.py", True),
        ("docs/controls.yml", True),
        (".githooks/pre-commit", True),
        (".gitattributes", True),
        ("frontend/.gitattributes", True),
        ("CODEOWNERS", True),
        ("docs/CODEOWNERS", True),
        # the tests that hold the checks to their rules, and what every backend test runs under
        ("backend/tests/test_outside_review.py", True),
        ("backend/tests/test_repo_rulesets.py", True),
        ("backend/tests/conftest.py", True),
        ("backend/conftest.py", True),
        ("CLAUDE.md", True),
        ("backend/CLAUDE.md", True),
        (".claude/settings.json", True),
        (".mcp.json", True),
        # the file an agent reads in place of its instructions, and an agent's settings in any folder
        ("AGENTS.override.md", True),
        ("frontend/AGENTS.override.md", True),
        ("CLAUDE.local.md", True),
        ("backend/.claude/rules/example.md", True),
        ("frontend/.codex/config.toml", True),
        (".agent/rules/example.md", True),
        (".cursorrules", True),
        ("CONTRIBUTING.md", True),
        ("LICENSE", True),
        ("macos/scripts/notarize.sh", True),
        ("macos/shell/Package.resolved", True),
        ("ops/aws/images.template.yml", True),
        ("Dockerfile", True),
        ("ops/postgres/Dockerfile", True),
        ("tests/browser/Dockerfile", True),
        ("docker-compose.pull.yml", True),
        ("docker-compose.override.yml", True),
        ("tests/browser/compose.yml", True),
        ("frontend/package.json", True),
        ("tests/browser/package-lock.json", True),
        ("frontend/.npmrc", True),
        ("backend/uv.lock", True),
        ("backend/pyproject.toml", True),
        ("pyproject.toml", True),
        ("backend/requirements-dev.txt", True),
        # the file a tool reads in place of a listed one, added beside it or nearer the files it is run on
        ("frontend/npm-shrinkwrap.json", True),
        ("backend/pytest.ini", True),
        ("backend/pytest.toml", True),
        ("backend/.pytest.toml", True),
        ("backend/tests/pytest.ini", True),
        ("backend/ruff.toml", True),
        ("backend/tests/.ruff.toml", True),
        ("frontend/vite.config.ts", True),
        ("frontend/vite.config.js", True),
        ("frontend/vite.config.mts", True),
        ("frontend/vitest.config.mjs", True),
        ("frontend/eslint.config.cjs", True),
        ("tests/browser/playwright.config.js", True),
        ("frontend/tsconfig.json", True),
        ("frontend/tsconfig.app.json", True),
        ("frontend/index.html", True),
        ("frontend/postcss.config.js", True),
        ("frontend/.postcssrc.json", True),
        ("backend/migrations/versions/0001_x.py", True),
        ("backend/alembic.ini", True),
        ("backend/scripts/splunk_stand_in.py", True),
        # the server, by folder
        ("backend/app/core/vuln.py", True),
        ("backend/app/api/devices.py", True),
        ("backend/app/api/passkeys.py", True),
        ("backend/app/core/a_new_module.py", True),
        ("backend/app/schemas/devices.py", True),
        # and its tests whose path says what they are of
        ("backend/tests/test_base_url_egress.py", True),
        ("backend/tests/auth/test_sign_in.py", True),
        # what an ordinary contribution changes
        ("README.md", False),
        ("docs/troubleshooting.md", False),
        ("docs/BRANCHING.md", False),
        ("frontend/src/features/ai/AppleRequirements.tsx", False),
        ("frontend/src/features/ai/AppleRequirements.test.tsx", False),
        ("frontend/src/main.tsx", False),
        ("frontend/src/index.html", False),
        ("frontend/src/agents/list.ts", False),
        ("backend/tests/test_devices.py", False),
        ("backend/tests/snapshots/openapi.json", False),
        ("backend/apps.py", False),
        ("docs/package.json.md", False),
        ("docs/conftest.py.md", False),
    ],
)
def test_the_list_reads_a_path(path, listed):
    assert bool(review.group_of(CONTROL, path)) is listed


@in_a_checkout
def test_a_test_that_reads_the_checks_folder_is_itself_on_the_list():
    """Take away a check's test and the check is held to nothing. So each of them is listed, and one added later must be."""
    tests = [path for path in TRACKED if path.startswith("backend/tests/") and path.endswith(".py")]
    readers = [path for path in tests if '".github"' in (ROOT / path).read_text()]
    assert "backend/tests/test_outside_review.py" in readers and "backend/tests/test_repo_rulesets.py" in readers
    assert [path for path in readers if review.group_of(CONTROL, path) != SETTINGS] == []


@pytest.mark.parametrize(
    "path",
    [
        "backend/app/core/x\nsecret.py",  # a line break is where `.` stops
        "frontend/package.json\n",  # and `$` matches before a final one, which would have read this as the manifest itself
        "docs/notes\n.md",
        "\nREADME.md",
        "docs/a\rb.md",
        "docs/a\tb.md",
        "docs/a\x00b.md",
        "docs/a\x7fb.md",
    ],
)
def test_a_name_with_a_line_break_or_another_control_character_is_listed_as_that_and_nothing_else(path):
    """Asked first, so the other lines are never read against such a name, by this script or by a reader of the JSON."""
    assert review.group_of(CONTROL, path) == ODD_NAMES
    assert _group_by_the_copy_alone(POLICY, path) == ODD_NAMES


def test_the_register_is_refused_in_words_when_it_is_not_in_shape(tmp_path):
    def refused(control: dict | None) -> str:
        body = {"controls": [control] if control else []}
        (tmp_path / "controls.yml").write_text(yaml.safe_dump(body))
        with pytest.raises(review.Unreadable) as caught:
            review.read_control(tmp_path / "controls.yml")
        return str(caught.value)

    good = {"id": "PR-11", "check": "outside-review", "severity": "block", "approvers": [OWNER]}
    paths = [{"group": "g", "patterns": [r"^x/"]}]
    assert "holds 0 `check: outside-review` entries" in refused(None)
    assert "it has no `id`" in refused({**good, "id": "", "paths": paths})
    assert "`approvers` names nobody" in refused({**good, "approvers": [], "paths": paths})
    assert "numeric account id" in refused({**good, "approvers": [{"login": "PazDak"}], "paths": paths})
    assert "numeric account id" in refused({**good, "approvers": [{"login": "PazDak", "id": True}], "paths": paths})
    for other in ("warn", "manual"):  # the check blocks or it is not this check: it has no advisory mode to word
        assert "`severity` is not block" in refused({**good, "severity": other, "paths": paths})
    assert "`paths` lists no group" in refused(good)
    assert "lists nothing" in refused({**good, "paths": [{"group": "g"}]})
    assert "not a regular expression" in refused({**good, "paths": [{"group": "g", "patterns": ["("]}]})
    (tmp_path / "controls.yml").write_text("controls: [")
    with pytest.raises(review.Unreadable, match="could not be read"):
        review.read_control(tmp_path / "controls.yml")
    with pytest.raises(review.Unreadable, match="could not be read"):
        review.read_control(tmp_path / "absent.yml")


def test_the_message_points_at_a_section_that_exists():
    place, heading = review.WHERE.split(" › ")
    assert f"\n## {heading}\n" in (ROOT / place).read_text()


# ---- the verdict -----------------------------------------------------------------------


def test_a_pull_request_from_this_repository_passes_without_the_register_or_github(monkeypatch, github, capsys):
    """No pull request can mend this check for itself, so one from here must pass whatever state the register is in."""
    monkeypatch.setattr(review, "read_control", lambda: pytest.fail("the register was opened"))
    assert review.run(_event(head_repo=HERE)) == 0
    assert github["asked"] == []
    assert "reads only pull requests that come from a fork" in capsys.readouterr().out


def test_where_the_head_branch_lives_is_what_makes_it_outside():
    assert review.is_outside(_event()["pull_request"])
    assert review.is_outside(_event(head_repo=None)["pull_request"])  # the fork was deleted after the pull request opened
    assert review.is_outside(_event(head_repo="PazDak/LoonInspect")["pull_request"])  # the owner's own fork is a fork
    assert not review.is_outside(_event(head_repo=HERE)["pull_request"])


def test_an_outside_pull_request_that_touches_nothing_listed_passes(github, capsys):
    github["files"] = [_file("frontend/src/features/ai/AppleRequirements.tsx"), _file("docs/troubleshooting.md")]
    assert review.run(_event()) == 0
    out = capsys.readouterr().out
    assert "PR-11: ok: a pull request from a fork that changes none of the listed paths (2 files read)" in out
    assert not any(line.startswith("::") for line in out.splitlines())


def test_a_listed_file_fails_and_the_words_name_it_and_what_comes_next(github, capsys):
    github["files"] = [_file("frontend/src/App.tsx"), _file(".github/workflows/ci.yml"), _file("backend/uv.lock")]
    assert review.run(_event()) == 1
    out = capsys.readouterr().out
    assert f"listed: .github/workflows/ci.yml ({SETTINGS})" in out
    assert "listed: backend/uv.lock (dependencies and their lockfiles)" in out
    (said,) = [line for line in out.splitlines() if line.startswith("::error title=Outside review::PR-11: ")]
    assert "comes from a fork" in said and "not a finding against the change" in said
    assert f"Files: .github/workflows/ci.yml ({SETTINGS}); backend/uv.lock" in said
    assert "There is nothing for its author to do. Where it stands: PazDak has not approved this commit." in said
    assert f"({HEAD[:12]}) and the check has run again" in said and "a later push needs a new approval" in said
    assert "`gh run rerun 4242`" in said and "CONTRIBUTING.md › Pull requests from a fork" in said
    assert "frontend/src/App.tsx" not in said


def test_the_owners_approval_of_this_commit_passes_and_says_what_the_result_does_not_follow(github, capsys):
    github["files"] = [_file("backend/uv.lock")]
    github["reviews"] = [
        _review("COMMENTED"),
        _review("APPROVED"),
        _review("COMMENTED"),
        _review("PENDING"),
        _review("COMMENTED", user=None),  # a comment by an account that no longer exists changes no approval
    ]
    assert review.run(_event()) == 0
    out = capsys.readouterr().out
    assert "listed: backend/uv.lock" in out and "PR-11: ok: PazDak approved this commit" in out
    (note,) = [line for line in out.splitlines() if line.startswith("::")]
    assert note.startswith(
        f"::notice title=Outside review::PR-11: PazDak approved this commit ({HEAD[:12]}), so this run passes."
    )
    assert "no review starts this check, so if that approval is withdrawn, run the check again and it fails" in note


@pytest.mark.parametrize(
    "withdrawn",
    [
        [_review("APPROVED"), _review("CHANGES_REQUESTED")],  # the owner asks for changes after approving
        [_review("DISMISSED")],  # the approval is dismissed, which turns its own row
        [_review("APPROVED"), _review("COMMENTED"), _review("DISMISSED")],
    ],
)
def test_an_approval_withdrawn_without_a_push_fails_the_check_the_next_time_it_runs(github, capsys, withdrawn):
    """No review starts the check, so a pass stays as it was until the check is run again. Run again, it fails."""
    github["files"], github["reviews"] = [_file("backend/uv.lock")], [_review("APPROVED")]
    assert review.run(_event()) == 0
    assert "if that approval is withdrawn, run the check again and it fails" in capsys.readouterr().out
    github["reviews"] = withdrawn  # the same commit, and nothing pushed
    assert review.run(_event()) == 1
    assert "Where it stands: PazDak" in _refused(capsys)


NO_COMMIT = (
    "GitHub does not say which commit PazDak's approval was given on, so it stands for none, and this commit needs its own"
)


@pytest.mark.parametrize(
    ("reviews", "stands"),
    [
        ([], "PazDak has not approved this commit"),
        ([_review("COMMENTED")], "PazDak has not approved this commit"),
        (
            [_review("APPROVED", EARLIER)],
            f"PazDak approved another commit ({EARLIER[:12]}), and this commit needs its own approval",
        ),
        ([_review("APPROVED"), _review("CHANGES_REQUESTED")], "PazDak asked for changes"),
        ([_review("DISMISSED")], "PazDak's approval was dismissed"),
        ([_review("APPROVED", user=STRANGER)], "PazDak has not approved this commit"),
        # an approval GitHub gives no commit for is an approval of none: nothing is known about which commit it was
        ([_review("APPROVED", commit=None)], f"{NO_COMMIT} approval"),
        ([_review("APPROVED", commit="")], f"{NO_COMMIT} approval"),
        ([_review("APPROVED", commit="unreadable")], f"{NO_COMMIT} approval"),
        ([_review("APPROVED", commit=HEAD[:39])], f"{NO_COMMIT} approval"),
        ([_review("APPROVED", commit=7)], f"{NO_COMMIT} approval"),
        ([_review("APPROVED"), _review("APPROVED", commit=None)], f"{NO_COMMIT} approval"),
    ],
)
def test_anything_short_of_the_owners_approval_of_this_commit_does_not_pass(github, capsys, reviews, stands):
    github["files"], github["reviews"] = [_file("backend/migrations/versions/0200_x.py")], reviews
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert f"Where it stands: {stands}." in said and "earlier commit" not in said


def test_an_approval_after_a_request_for_changes_is_the_one_that_stands(github):
    github["files"] = [_file("Dockerfile")]
    github["reviews"] = [
        _review("CHANGES_REQUESTED"),
        _review("APPROVED", EARLIER),
        _review("APPROVED", commit=None),
        _review("APPROVED"),
    ]
    assert review.run(_event()) == 0


@pytest.mark.parametrize(
    ("moved", "line"),
    [
        # off a listed path: the path it left, then where it went
        (
            _file("docs/notes/egress.md", was="backend/app/core/egress.py"),
            f"backend/app/core/egress.py ({SERVER}), now docs/notes/egress.md",
        ),
        # between two listed paths: both names, each with its group, so the module that left is not hidden by where it landed
        (
            _file(".github/notes.md", was="backend/app/core/auth.py"),
            f"backend/app/core/auth.py ({SERVER}), now .github/notes.md ({SETTINGS})",
        ),
        # onto a listed path from an unlisted one
        (_file(".github/notes.md", was="docs/notes.md"), f".github/notes.md ({SETTINGS})"),
        # a copy leaves the listed file where it was, and the words do not say it moved
        (
            _file("docs/auth.py.txt", was="backend/app/core/auth.py", status="copied"),
            f"backend/app/core/auth.py ({SERVER}), copied to docs/auth.py.txt",
        ),
        (_file("macos/scripts/notarize.sh", status="removed"), f"macos/scripts/notarize.sh ({MAC})"),
        # the check's own tests, changed or taken away
        (_file("backend/tests/test_outside_review.py"), f"backend/tests/test_outside_review.py ({SETTINGS})"),
        (_file("backend/tests/test_outside_review.py", status="removed"), f"backend/tests/test_outside_review.py ({SETTINGS})"),
    ],
)
def test_a_file_changed_moved_or_removed_is_listed_by_every_listed_name_it_had(github, capsys, moved, line):
    github["files"] = [moved]
    assert review.run(_event()) == 1
    out = capsys.readouterr().out
    assert f"listed: {line}\n" in out and f"Files: {line}. " in out


def test_a_long_list_is_named_in_part_and_counted(github, capsys):
    github["files"] = [_file(f"macos/scripts/s{n}.sh") for n in range(review.SHOWN + 5)]
    assert review.run(_event()) == 1
    out = capsys.readouterr().out
    assert "; and 5 more, all in this job's log." in out
    assert out.count("listed: ") == review.SHOWN + 5


def test_a_fork_pull_request_by_the_only_approver_says_it_cannot_pass_and_where_to_open_it(monkeypatch, github, capsys):
    """GitHub lets nobody approve their own pull request, so the owner's own fork has no approval to wait for."""
    github["files"] = [_file("backend/uv.lock")]
    assert review.run(_event(head_repo="PazDak/LoonInspect", author=OWNER)) == 1
    said = _refused(capsys)
    assert "It cannot pass from a fork: its author, PazDak, is the only account whose approval this check takes" in said
    assert "GitHub lets nobody approve their own pull request. Open it from a branch in this repository instead" in said
    assert "Files: backend/uv.lock (dependencies and their lockfiles). " in said
    assert "Maintainer:" not in said and "has approved this commit" not in said and "Re-run" not in said
    # nothing listed, nothing to approve: the owner's fork passes like anyone's
    github["files"] = [_file("README.md")]
    assert review.run(_event(head_repo="PazDak/LoonInspect", author=OWNER)) == 0
    capsys.readouterr()
    # a second account in the register can approve it, so it waits for an approval like any other
    second = {**CONTROL, "approvers": [OWNER, {"login": "second", "id": 99}]}
    monkeypatch.setattr(review, "read_control", lambda: second)
    github["files"] = [_file("backend/uv.lock")]
    assert review.run(_event(head_repo="PazDak/LoonInspect", author=OWNER)) == 1
    assert "Where it stands: PazDak or second has not approved this commit." in _refused(capsys)
    github["reviews"] = [_review("APPROVED", user={"login": "second", "id": 99})]
    assert review.run(_event(head_repo="PazDak/LoonInspect", author=OWNER)) == 0


# ---- what cannot be read does not pass --------------------------------------------------


@pytest.mark.parametrize("gone", ["files", "reviews"])
def test_a_read_github_refuses_fails_the_check(github, capsys, gone):
    github["files"], github["gone"] = [_file("README.md")], gone
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert "could not finish reading it, so it does not pass: GitHub's API refused the read (HTTP 502)." in said
    assert "Nothing was judged about the change itself." in said


def test_a_list_shorter_than_the_count_fails_the_check(github, capsys):
    github["files"], github["pulls"] = [_file(f"docs/{n}.md") for n in range(3000)], [{"changed_files": 3400}] * 2
    assert review.run(_event()) == 1
    assert "GitHub lists 3000 of this pull request's 3400 changed files and no more" in _refused(capsys)
    github["files"], github["pulls"] = [_file("README.md")], [{"changed_files": 2}] * 2
    assert review.run(_event()) == 1
    assert "GitHub counts 2 changed files and listed 1, so the list cannot be trusted yet" in _refused(capsys)


UNKNOWN_KIND = "a changed file with a kind of change this check does not know"


@pytest.mark.parametrize(
    ("row", "why"),
    [
        ({"filename": None, "status": "modified"}, "a changed file without its name"),
        ({"filename": "", "status": "modified"}, "a changed file without its name"),
        ({"filename": 7, "status": "modified"}, "a changed file without its name"),
        ("README.md", "a changed file without its name"),
        ({"filename": "docs/a.md"}, "a changed file without saying how it changed"),
        ({"filename": "docs/a.md", "status": None}, "a changed file without saying how it changed"),
        ({"filename": "docs/a.md", "status": ""}, "a changed file without saying how it changed"),
        # a kind GitHub does not use is not read as an edit: in capitals, a move would have gone by with no earlier name
        ({"filename": "docs/a.md", "status": "RENAMED"}, UNKNOWN_KIND),
        ({"filename": "docs/a.md", "status": "Renamed", "previous_filename": "backend/app/core/auth.py"}, UNKNOWN_KIND),
        ({"filename": "docs/a.md", "status": "moved"}, UNKNOWN_KIND),
        ({"filename": "docs/a.md", "status": " modified"}, UNKNOWN_KIND),
        ({"filename": "docs/a.md", "status": 7}, UNKNOWN_KIND),
        ({"filename": "docs/a.md", "status": ["renamed"]}, UNKNOWN_KIND),
        ({"filename": "docs/a.md", "status": "renamed"}, "a renamed file without the name it had"),
        ({"filename": "docs/a.md", "status": "renamed", "previous_filename": None}, "a renamed file without the name it had"),
        ({"filename": "docs/a.md", "status": "copied"}, "a copied file without the name it had"),
        (
            {"filename": "docs/a.md", "status": "renamed", "previous_filename": ""},
            "a changed file whose earlier name is not text",
        ),
        (
            {"filename": "docs/a.md", "status": "modified", "previous_filename": 7},
            "a changed file whose earlier name is not text",
        ),
    ],
)
def test_a_file_row_the_check_cannot_read_fails_it(github, capsys, row, why):
    """The count of rows says nothing about what is in them: a row with no name would have counted as a file that was read."""
    github["files"] = [_file("docs/b.md"), row]
    assert review.run(_event()) == 1
    assert f"so it does not pass: GitHub listed {why}." in _refused(capsys)


@pytest.mark.parametrize("status", sorted(review.CHANGES - review.MOVED))
def test_every_kind_of_change_github_names_is_read(github, status):
    github["files"] = [_file("docs/a.md", status=status)]
    assert review.run(_event()) == 0
    github["files"] = [_file("backend/uv.lock", status=status)]
    assert review.run(_event()) == 1


def test_one_file_listed_twice_does_not_stand_in_for_another(github, capsys):
    github["files"] = [_file("docs/a.md"), _file("docs/a.md")]
    assert review.run(_event()) == 1
    assert "GitHub listed one changed file twice" in _refused(capsys)


NO_ACCOUNT = "a review that gives or takes back an approval with no account behind it"


@pytest.mark.parametrize(
    ("later", "why"),
    [
        (_review(None), "a review in a state this check does not know"),
        (_review("REJECTED"), "a review in a state this check does not know"),
        (_review("approved"), "a review in a state this check does not know"),
        (_review("COMMENTED", user=STRANGER) | {"state": 7}, "a review in a state this check does not know"),
        (_review("COMMENTED", user=STRANGER) | {"state": ["DISMISSED"]}, "a review in a state this check does not know"),
        ("APPROVED", "a review in a state this check does not know"),
        (_review("COMMENTED", user="PazDak"), "a review without saying whose it is"),
        (_review("COMMENTED", user={"login": "PazDak"}), "a review without saying whose it is"),
        (_review("COMMENTED", user={"login": "PazDak", "id": "18309415"}), "a review without saying whose it is"),
        (_review("CHANGES_REQUESTED", user={"login": None, "id": None}), "a review without saying whose it is"),
        (_review("COMMENTED", user={}), "a review without saying whose it is"),
        # a review that could be the owner taking the approval back, with nothing to say whose it is
        (_review("CHANGES_REQUESTED", user=None), NO_ACCOUNT),
        (_review("DISMISSED", user=None), NO_ACCOUNT),
        (_review("APPROVED", user=None), NO_ACCOUNT),
        ({"state": "CHANGES_REQUESTED", "commit_id": HEAD}, NO_ACCOUNT),  # the row carries no `user` at all
    ],
)
def test_a_review_the_check_cannot_read_never_leaves_an_earlier_approval_standing(github, capsys, later, why):
    github["files"], github["reviews"] = [_file("backend/uv.lock")], [_review("APPROVED"), later]
    assert review.run(_event()) == 1
    assert f"so it does not pass: GitHub listed {why}" in _refused(capsys)


def test_a_review_with_no_account_behind_it_says_what_the_way_on_is(github, capsys):
    github["files"], github["reviews"] = (
        [_file("backend/uv.lock")],
        [_review("APPROVED"), _review("CHANGES_REQUESTED", user=None)],
    )
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert "cannot say whether it took back an approval this pull request was given" in said
    assert "the same commits opened as a new pull request are read without it" in said


@pytest.mark.parametrize("user", [{"login": "PazDak", "id": 7}, {"login": "renamed", "id": 18309415}])
def test_a_review_that_matches_the_register_in_part_is_nobodys_and_fails_the_check(github, capsys, user):
    """The same login on another account, or the owner's account under another login: the check does not guess which."""
    github["files"], github["reviews"] = (
        [_file("backend/uv.lock")],
        [_review("APPROVED"), _review("CHANGES_REQUESTED", user=user)],
    )
    assert review.run(_event()) == 1
    assert "matches PazDak in the register by login or by account id but not by both" in _refused(capsys)


@pytest.mark.parametrize("heads", [[EARLIER, EARLIER], [HEAD, EARLIER]])
def test_a_pull_request_that_moved_while_it_was_read_fails_this_run(github, capsys, heads):
    github["files"], github["pulls"] = [_file("README.md")], [{"head": head} for head in heads]
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert f"this run read commit {HEAD[:12]}, and the pull request has moved to {EARLIER[:12]}, which has its own run" in said
    assert "There is nothing to do with this one." in said


HELD = f"this run was started with the pull request held against commit {BASE[:12]} of `main`, and it is now held against"


@pytest.mark.parametrize(
    ("pulls", "why"),
    [
        # pointed at another branch, before the read or during it
        ([{"base": "release"}] * 2, "this run was started for a pull request into `main`, and the pull request now points at"),
        ([{"base": "main"}, {"base": "release"}], "now points at another branch. Pointing it back starts a run of its own"),
        # held against another commit of the same branch than the event says: both reads agree, and neither is this run's
        ([{"base_sha": EARLIER}] * 2, f"{HELD} {EARLIER[:12]}. The change that moved it started a run of its own"),
        ([{"base_sha": BASE}, {"base_sha": EARLIER}], f"{HELD} {EARLIER[:12]}"),
        ([{"base_sha": EARLIER}, {"base_sha": BASE}], f"{HELD} {EARLIER[:12]}"),
    ],
)
def test_a_run_started_for_one_base_does_not_judge_another(github, capsys, pulls, why):
    """Pointing a pull request at another branch changes its files and leaves its head commit where it was."""
    github["files"], github["pulls"] = [_file("README.md")], pulls
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert why in said and "There is nothing to do with this one." in said


def test_a_count_of_files_that_changed_under_one_head_fails_this_run(github, capsys):
    github["files"], github["pulls"] = [_file("README.md")], [{"changed_files": 2}, {"changed_files": 1}]
    assert review.run(_event()) == 1  # the later count agrees with the list, and the earlier one did not
    assert "the pull request's count of files changed while it was being read" in _refused(capsys)


@pytest.mark.parametrize("base_sha", ["main", "", BASE[:39], BASE.upper(), "None"])
def test_an_event_that_names_no_base_commit_is_not_read(github, capsys, base_sha):
    assert review.run(_event(base_sha=base_sha)) == 1
    assert "the event does not name the commit the pull request is held against" in _refused(capsys)
    assert github["asked"] == []


def test_an_error_the_check_does_not_know_fails_it_and_prints_only_its_kind(monkeypatch, github, capsys):
    def stopped(repo, number):
        raise RuntimeError("macos/##[error]forged\n::notice::x")

    monkeypatch.setattr(review, "read_files", stopped)
    assert review.run(_event()) == 1
    (said,) = capsys.readouterr().out.splitlines()
    assert said.startswith("::error title=Outside review::PR-11: ") and "(RuntimeError), so it does not pass" in said
    assert "forged" not in said and "##" not in said


def test_a_register_that_cannot_be_read_holds_back_the_outside_pull_request(monkeypatch, github, capsys):
    def broken():
        raise review.Unreadable("docs/controls.yml could not be read (ScannerError)")

    monkeypatch.setattr(review, "read_control", broken)
    github["files"] = [_file("README.md")]
    assert review.run(_event()) == 1
    assert "outside-review: this pull request comes from a fork" in capsys.readouterr().out


def test_an_event_without_a_pull_request_is_an_error_not_a_pass(monkeypatch, tmp_path, capsys):
    whole = _event()["pull_request"]
    bodies = [
        "{}",
        "not json",
        json.dumps({"pull_request": {**whole, "head": {"sha": 1}}}),
        json.dumps({"pull_request": {**whole, "base": {"sha": BASE, "repo": {"full_name": HERE}}}}),  # no base branch
        json.dumps({"pull_request": {**whole, "base": {"ref": "main", "repo": {"full_name": HERE}}}}),  # no base commit
        json.dumps({"pull_request": {**whole, "base": {"ref": "main", "sha": None, "repo": {"full_name": HERE}}}}),
        json.dumps({"pull_request": {**whole, "number": "seven"}}),
    ]
    for body in bodies:
        (tmp_path / "event.json").write_text(body)
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
        assert review.main([]) == 2
        assert "describes no pull request" in capsys.readouterr().out
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    assert review.main([]) == 2


def test_the_event_file_is_where_the_job_starts(monkeypatch, tmp_path, github, capsys):
    (tmp_path / "event.json").write_text(json.dumps(_event(head_repo=HERE)))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    assert review.main([]) == 0
    (tmp_path / "event.json").write_text(json.dumps(_event()))
    github["files"] = [_file("ops/aws/pod.template.yml")]
    assert review.main([]) == 1
    assert "listed: ops/aws/pod.template.yml (images and deployment)" in capsys.readouterr().out


def test_a_head_that_is_not_a_commit_id_is_not_read(github, capsys):
    assert review.run(_event(head="main")) == 1
    assert "the event names no head commit" in capsys.readouterr().out
    assert github["asked"] == []


# ---- what GitHub is asked, and its answer as GitHub writes it ---------------------------------
#
# The tests above plant the three reads. These plant `gh` itself, so each read is the one command it sends, and the text
# it is answered with is a response as GitHub's API writes one: whole rows, with every field a row comes with. Nothing is
# picked out of a row on the way in, so there is no projection for a field to go missing from.

PULL, FILES, REVIEWS = (f"repos/{HERE}/pulls/1375{rest}" for rest in ("", "/files?per_page=100", "/reviews?per_page=100"))


def _raw_account(account: dict) -> dict:
    return {**account, "node_id": "MDQ6VXNlcjE=", "type": "User", "site_admin": False, "html_url": "https://github.com/x"}


def _raw_pull(changed_files: int = 2, **base) -> dict:
    side = {"user": _raw_account(STRANGER), "repo": {"id": 2, "full_name": FORK, "fork": True, "private": False}}
    return {
        "url": f"https://api.github.com/{PULL}",
        "id": 3141592653,
        "number": 1375,
        "state": "open",
        "locked": False,
        "title": "Tidy the sign-in page",
        "user": _raw_account(STRANGER),
        "body": "…",
        "head": {"label": "someone:patch-1", "ref": "patch-1", "sha": HEAD, **side},
        "base": {"label": "LoonSecIO:main", "ref": "main", "sha": BASE, **side, "repo": {"id": 1, "full_name": HERE}, **base},
        "author_association": "FIRST_TIME_CONTRIBUTOR",
        "draft": False,
        "merged": False,
        "mergeable": True,
        "commits": 1,
        "additions": 12,
        "deletions": 3,
        "changed_files": changed_files,
    }


def _raw_file(name: str, status: str = "modified", was: str | None = None) -> dict:
    row = {
        "sha": "d" * 40,
        "filename": name,
        "status": status,
        "additions": 4,
        "deletions": 1,
        "changes": 5,
        "blob_url": f"https://github.com/{FORK}/blob/{HEAD}/x",
        "raw_url": f"https://github.com/{FORK}/raw/{HEAD}/x",
        "contents_url": f"https://api.github.com/repos/{FORK}/contents/x?ref={HEAD}",
        "patch": '@@ -1,2 +1,5 @@\n-a\n+b\n+{"filename": "backend/app/core/auth.py"}',
    }
    return {**row, "previous_filename": was} if was else row


def _raw_review(state: str, commit: str | None = HEAD, user: dict | None = OWNER, n: int = 1) -> dict:
    return {
        "id": 2_000_000_000 + n,
        "node_id": "PRR_kwDO",
        "user": _raw_account(user) if user else None,
        "body": "",
        "state": state,
        "html_url": f"https://github.com/{HERE}/pull/1375#pullrequestreview-{n}",
        "pull_request_url": f"https://api.github.com/{PULL}",
        "author_association": "OWNER",
        "_links": {"html": {"href": "https://github.com/x"}},
        "submitted_at": "2026-12-30T18:00:00Z",
        "commit_id": commit,
    }


@pytest.fixture
def gh(monkeypatch):
    """`gh` at the process: `answers` maps the one path each read asks for to the text it is answered with."""
    planted = SimpleNamespace(answers={}, asked=[])

    def run(command, **how):
        # The whole command, so a projection or a filter added to it is seen here: every field of every row arrives.
        assert command == ["gh", "api", "--paginate", command[-1]] and len(command) == 4, command
        assert how["check"] is True and how["capture_output"] is True and how["encoding"] == "utf-8" and how["timeout"] == 120
        planted.asked.append(command[-1])
        return SimpleNamespace(stdout=planted.answers[command[-1]])

    monkeypatch.setattr(review.subprocess, "run", run)
    monkeypatch.setenv("GITHUB_RUN_ID", "4242")
    return planted


def _answer(gh, files: list, reviews: list, **pull) -> None:
    gh.answers.update({PULL: json.dumps(_raw_pull(len(files), **pull)), FILES: json.dumps(files), REVIEWS: json.dumps(reviews)})


def test_each_read_is_one_command_and_the_answer_is_read_as_github_wrote_it(gh, capsys):
    _answer(gh, [_raw_file("docs/a.md"), _raw_file("backend/uv.lock")], [_raw_review("COMMENTED", user=STRANGER)])
    assert review.read_pull(HERE, 1375) == {"head": HEAD, "base": "main", "base_sha": BASE, "changed_files": 2}
    assert review.read_files(HERE, 1375) == [_raw_file("docs/a.md"), _raw_file("backend/uv.lock")]
    assert review.read_reviews(HERE, 1375) == [_raw_review("COMMENTED", user=STRANGER)]
    assert gh.asked == [PULL, FILES, REVIEWS]
    gh.asked.clear()
    assert review.run(_event()) == 1
    assert gh.asked == [PULL, FILES, REVIEWS, PULL]  # the pull request once before the files and once after the reviews
    out = capsys.readouterr().out
    assert f"read: 2 changed files, 1 reviews, at commit {HEAD[:12]}\n" in out
    assert "listed: backend/uv.lock (dependencies and their lockfiles)\n" in out and "backend/app/core/auth.py" not in out


@pytest.mark.parametrize("between", ["", "\n", " \r\n\t "])
def test_a_listing_that_came_in_pages_is_read_whole(gh, between):
    """`gh` writes the pages as one list or as one list after another, by its version. Either way no row is dropped."""
    rows = [_raw_file(f"docs/{n}.md") for n in range(5)]
    gh.answers[FILES] = between.join(json.dumps(page) for page in (rows[:2], rows[2:4], rows[4:])) + between
    assert review.read_files(HERE, 1375) == rows
    gh.answers[FILES] = json.dumps(rows, indent=2)
    assert review.read_files(HERE, 1375) == rows
    gh.answers[FILES] = "[]"
    assert review.read_files(HERE, 1375) == []


def test_a_move_is_read_from_the_row_github_wrote(gh, capsys):
    """The earlier name and the kind of change are fields of the raw row; were either not read, this would pass."""
    _answer(gh, [_raw_file("docs/notes/egress.md", "renamed", was="backend/app/core/egress.py")], [])
    assert review.run(_event()) == 1
    assert f"Files: backend/app/core/egress.py ({SERVER}), now docs/notes/egress.md. " in _refused(capsys)
    _answer(gh, [{key: value for key, value in _raw_file("docs/a.md").items() if key != "status"}], [])
    assert review.run(_event()) == 1
    assert "GitHub listed a changed file without saying how it changed" in _refused(capsys)
    _answer(gh, [_raw_file("docs/a.md", "RENAMED")], [])
    assert review.run(_event()) == 1
    assert f"GitHub listed {UNKNOWN_KIND}" in _refused(capsys)


def test_whose_review_it_is_and_which_commit_are_read_from_the_row_github_wrote(gh, capsys):
    files = [_raw_file("backend/uv.lock")]
    _answer(gh, files, [_raw_review("COMMENTED", user=STRANGER, n=1), _raw_review("APPROVED", n=2)])
    assert review.run(_event()) == 0
    assert "PR-11: ok: PazDak approved this commit" in capsys.readouterr().out
    _answer(gh, files, [_raw_review("APPROVED", commit=EARLIER)])
    assert review.run(_event()) == 1
    assert f"PazDak approved another commit ({EARLIER[:12]})" in _refused(capsys)
    _answer(gh, files, [_raw_review("APPROVED", user=STRANGER)])
    assert review.run(_event()) == 1
    assert "PazDak has not approved this commit" in _refused(capsys)
    # the account behind a review is gone, which GitHub writes as `"user": null`
    _answer(gh, files, [_raw_review("APPROVED", n=1), _raw_review("CHANGES_REQUESTED", user=None, n=2)])
    assert review.run(_event()) == 1
    assert f"GitHub listed {NO_ACCOUNT}" in _refused(capsys)
    _answer(gh, files, [_raw_review("APPROVED", n=1), _raw_review("COMMENTED", user=None, n=2)])
    assert review.run(_event()) == 0
    capsys.readouterr()
    _answer(gh, files, [_raw_review("APPROVED", user={"login": "PazDak", "id": 7})])
    assert review.run(_event()) == 1
    assert "matches PazDak in the register by login or by account id but not by both" in _refused(capsys)


def test_the_commit_a_pull_request_is_held_against_is_read_from_github_and_held_to_the_event(gh, capsys):
    _answer(gh, [_raw_file("README.md")], [])
    assert review.run(_event()) == 0
    capsys.readouterr()
    _answer(gh, [_raw_file("README.md")], [], sha=EARLIER)  # GitHub's two answers agree with each other and not with the event
    assert review.run(_event()) == 1
    assert f"{HELD} {EARLIER[:12]}. The change that moved it started a run of its own" in _refused(capsys)
    _answer(gh, [_raw_file("README.md")], [], ref="release")
    assert review.run(_event()) == 1
    assert "the pull request now points at another branch" in _refused(capsys)


@pytest.mark.parametrize(
    ("pull", "why"),
    [
        (_raw_pull(1, sha="main"), "did not name the pull request's head commit and the commit it is held against"),
        (_raw_pull(1, sha=BASE[:39] + "g"), "did not name the pull request's head commit and the commit it is held against"),
        (_raw_pull(1, sha=None), "did not name the pull request's head commit and the commit it is held against"),
        (_raw_pull(1) | {"head": None}, "did not name the pull request's head commit and the commit it is held against"),
        (_raw_pull(1) | {"base": "main"}, "did not name the pull request's head commit and the commit it is held against"),
        (_raw_pull(1, ref=""), "did not name the branch the pull request points at"),
        (_raw_pull(1, ref=None), "did not name the branch the pull request points at"),
        (_raw_pull(1) | {"changed_files": None}, "did not count the pull request's files"),
        (_raw_pull(1) | {"changed_files": True}, "did not count the pull request's files"),
        ([_raw_pull(1)], "did not name the pull request's head commit and the commit it is held against"),
        ({"message": "Not Found", "status": "404"}, "did not name the pull request's head commit"),
    ],
)
def test_a_pull_request_github_does_not_describe_whole_is_not_read(gh, capsys, pull, why):
    _answer(gh, [_raw_file("README.md")], [])
    gh.answers[PULL] = json.dumps(pull)
    assert review.run(_event()) == 1
    assert f"so it does not pass: GitHub's API {why}" in _refused(capsys)


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ('{"message": "Not Found", "status": "404"}', "answered a listing with something that is not a list"),
        ('[{"filename": "README.md", "status": "modified"}] {"message": "x"}', "answered a listing with something that is not"),
        ("null", "answered a listing with something that is not a list"),
        ("<html>rate limited</html>", "answered with something that is not JSON"),
        ('[{"filename": "README.md"', "answered with something that is not JSON"),
    ],
)
def test_an_answer_that_is_not_a_listing_is_not_read_as_an_empty_one(gh, capsys, text, why):
    _answer(gh, [_raw_file("README.md")], [])
    gh.answers[FILES] = text
    assert review.run(_event()) == 1
    assert f"so it does not pass: GitHub's API {why}" in _refused(capsys)


@pytest.mark.parametrize(
    ("failure", "why"),
    [
        (FileNotFoundError("gh"), "the `gh` command is not on this runner, so GitHub could not be asked"),
        (subprocess.TimeoutExpired("gh", 120), "GitHub's API did not answer within two minutes"),
        (subprocess.CalledProcessError(1, "gh", stderr=""), "GitHub's API refused the read (no reason given)"),
        (
            subprocess.CalledProcessError(1, "gh", stderr="x\ngh: Bad credentials (HTTP 401)\n"),
            "GitHub's API refused the read (gh: Bad credentials (HTTP 401))",
        ),
        (
            subprocess.CalledProcessError(1, "gh", stderr="gh: ##[error]forged ::notice::x (HTTP 404)"),
            "GitHub's API refused the read (gh: #\\u0023[error]forged :\\u003anotice:\\u003ax (HTTP 404))",
        ),
        (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), "answered with something that is not JSON"),
    ],
)
def test_a_read_that_does_not_come_back_says_why(monkeypatch, capsys, failure, why):
    def refuse(command, **_):
        raise failure

    monkeypatch.setattr(review.subprocess, "run", refuse)
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert f"so it does not pass: {why}" in said or f"so it does not pass: GitHub's API {why}" in said


# ---- a file name is the contributor's, and is printed as one line of plain characters ------

HOSTILE = [
    "macos/x\n::error::forged",
    "macos/x\r\n::add-mask::y",
    "macos/%0A::warning::z",
    "macos/::stop-commands::t",
    "macos/\u2028::notice::u",
    "macos/\u0085::notice::v",
    'macos/"quoted" `tick`',
    # the older command form, which the runner takes from anywhere in a line
    "macos/##[error]forged",
    "macos/x ##[add-mask]y",
    "macos/###[stop-commands]t",
    "macos/#%23[warning]z",
]


def _one_plain_line_each(lines: list[str], name: str) -> None:
    assert [line.split("::")[1].split(" ")[0] for line in lines if line.startswith("::")] == ["error"]
    assert len(lines) == 3  # what was read, the one listed file, the one annotation
    shown = review._show(name)
    assert shown.isascii() and shown.isprintable() and "::" not in shown and "%0A" not in shown
    assert "##" not in shown and not any("##" in line for line in lines)
    assert all(line.count("::") == 2 for line in lines if line.startswith("::"))
    group = ODD_NAMES if "\n" in name else MAC  # a name with a line break is listed as that before any other line is asked
    assert f"listed: {shown} ({group})" == lines[1]


@pytest.mark.parametrize("name", HOSTILE)
def test_a_file_name_cannot_start_a_line_or_a_workflow_command(github, capsys, name):
    github["files"] = [_file(name)]
    assert review.run(_event()) == 1
    _one_plain_line_each(capsys.readouterr().out.splitlines(), name)


@pytest.mark.parametrize("name", HOSTILE)
def test_a_file_name_arrives_whole_through_the_reader_that_asks_github(gh, capsys, name):
    """The same names, this time in `gh`'s output as text, the name's own characters raw in it.

    A name may hold a character that ends a line for `str.splitlines` and not for JSON (U+0085, U+2028). Read whole, such a
    name is listed like any other; split there, the pull request could never be read.
    """
    files = [_raw_file(name), _raw_file("docs/ordinary.md")]
    _answer(gh, files, [_raw_review("COMMENTED", user=STRANGER)])
    gh.answers[FILES] = json.dumps(files, ensure_ascii=False)
    assert review.read_files(HERE, 1375) == files
    assert review.run(_event()) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"read: 2 changed files, 1 reviews, at commit {HEAD[:12]}"
    _one_plain_line_each(lines, name)


# ---- the list written out as JSON, for a tool that does not read YAML ---------------------------

POLICY = json.loads(review.POLICY.read_text())
# One path for every expression in the list, so each of them is read once from the register and once from the copy.
# The `absent` ones are files the repository does not have, as one would arrive; the others are files it has.
SAMPLE = {
    r"[\x00-\x1f\x7f]": "docs/notes\n.md",
    r"^\.github/": ".github/workflows/ci.yml",
    r"^docs/controls\.yml$": "docs/controls.yml",
    r"^\.githooks/": ".githooks/pre-commit",
    r"(^|/)conftest\.py$": "backend/tests/conftest.py",
    r"(^|/)\.gitattributes$": "frontend/.gitattributes",
    r"^\.gitmodules$": ".gitmodules",
    r"^(docs/)?CODEOWNERS$": "docs/CODEOWNERS",
    r"(^|/)(CLAUDE|AGENTS)\.md$": "AGENTS.md",
    r"^(CONTRIBUTING|SECURITY)\.md$": "SECURITY.md",
    r"^LICENSE$": "LICENSE",
    r"(^|/)\.(claude|codex|cursor|gemini|agents?)/": "backend/.claude/rules/example.md",
    r"(^|/)(AGENTS\.override|CLAUDE\.local|GEMINI)\.md$": "frontend/AGENTS.override.md",
    r"(^|/)\.mcp\.json$": ".mcp.json",
    r"(^|/)\.cursorrules$": ".cursorrules",
    r"^macos/": "macos/scripts/notarize.sh",
    r"^ops/": "ops/aws/pod.template.yml",
    r"(^|/)Dockerfile[^/]*$": "tests/browser/Dockerfile",
    r"^\.dockerignore$": ".dockerignore",
    r"(^|/)(docker-)?compose[^/]*\.ya?ml$": "docker-compose.pull.yml",
    r"(^|/)package(-lock)?\.json$": "frontend/package-lock.json",
    r"(^|/)(pyproject\.toml|uv\.lock|\.python-version)$": "backend/uv.lock",
    r"(^|/)npm-shrinkwrap\.json$": "frontend/npm-shrinkwrap.json",
    r"(^|/)(\.?pytest\.(ini|toml)|tox\.ini|setup\.(cfg|py)|\.?ruff\.toml)$": "backend/pytest.toml",
    r"(^|/)\.npmrc$": "frontend/.npmrc",
    r"(^|/)\.yarnrc(\.yml)?$": ".yarnrc.yml",
    r"(^|/)(yarn\.lock|pnpm-lock\.yaml)$": "frontend/pnpm-lock.yaml",
    r"(^|/)uv\.toml$": "backend/uv.toml",
    r"(^|/)pip\.conf$": "pip.conf",
    r"(^|/)requirements[^/]*\.txt$": "backend/requirements-dev.txt",
    r"(^|/)(vite|vitest|eslint|playwright)\.config\.[cm]?[jt]s$": "frontend/vite.config.ts",
    r"(^|/)tsconfig[^/]*\.json$": "frontend/tsconfig.json",
    r"^frontend/index\.html$": "frontend/index.html",
    r"(^|/)vitest\.workspace\.[^/]+$": "frontend/vitest.workspace.ts",
    r"(^|/)(postcss\.config\.[cm]?[jt]s|\.postcssrc[^/]*)$": "frontend/.postcssrc.json",
    r"^backend/migrations/": "backend/migrations/env.py",
    r"^backend/alembic\.ini$": "backend/alembic.ini",
    r"(^|/)scripts/": "backend/scripts/splunk_stand_in.py",
    r"^backend/app/": "backend/app/main.py",
    r"^backend/tests/.*(auth|egress|credential|secret|crypto|token|passkey|permission|security|tls|rekey|mfa)": (
        "backend/tests/test_base_url_egress.py"
    ),
}


def _group_by_the_copy_alone(policy: dict, path: str) -> str | None:
    """How a tool holding only the JSON reads a path: nothing of the script and nothing of the register."""
    for group in policy["paths"]:
        if path in group["files"] or any(re.search(expression, path) for expression in group["patterns"] + group["absent"]):
            return group["group"]
    return None


def _digest(policy: dict) -> str:
    held = {key: value for key, value in policy.items() if key != "digest"}
    return hashlib.sha256(json.dumps(held, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def _whole(policy: dict) -> bool:
    """The copy's test of itself, as a reader with only the standard library runs it.

    The three values it expects, the counts taken again, and the digest taken again over every field but the digest.
    """
    counted = {
        "groups": len(policy["paths"]),
        "expressions": sum(len(group["patterns"]) + len(group["absent"]) for group in policy["paths"]),
        "files": sum(len(group["files"]) for group in policy["paths"]),
    }
    expected = (policy["schema"], policy["control"], policy["source"]) == (1, "PR-11", "docs/controls.yml")
    return expected and policy["counts"] == counted and policy["digest"] == _digest(policy)


def test_the_copy_is_the_register_entry_word_for_word(capsys):
    assert review.POLICY.read_text() == review.policy_text(review.read_control())
    assert review.policy_problem(CONTROL) is None
    assert review.main(["--policy"]) == 0  # the command that writes it writes exactly this
    assert capsys.readouterr().out == review.POLICY.read_text()


def test_the_copy_holds_every_group_and_every_expression():
    """Pinned, so a group or an expression cannot leave both files at once unnoticed: a change to the list changes these."""
    assert list(POLICY) == ["schema", "control", "source", "counts", "approvers", "paths", "digest"]
    assert POLICY["schema"] == 1 and POLICY["control"] == "PR-11" and POLICY["source"] == "docs/controls.yml"
    assert POLICY["counts"] == {"groups": 10, "expressions": 40, "files": 8}
    assert sum(len(group["patterns"]) for group in POLICY["paths"]) == 22
    assert sum(len(group["absent"]) for group in POLICY["paths"]) == 18
    assert POLICY["approvers"] == CONTROL["approvers"] == [OWNER]
    assert [group["group"] for group in POLICY["paths"]] == [group["group"] for group in CONTROL["paths"]]
    assert POLICY["paths"][0]["group"] == ODD_NAMES  # asked first, so no other line is read against such a name
    for copied, registered in zip(POLICY["paths"], CONTROL["paths"], strict=True):
        assert set(copied) == {"group", "patterns", "files", "absent"}
        for kind in ("patterns", "files", "absent"):  # line for line and in the register's order
            assert copied[kind] == registered.get(kind, []), (copied["group"], kind)
    assert _whole(POLICY)


def test_every_expression_reads_the_same_from_the_copy_as_from_the_register():
    """Every one of them, the ones for absent files among them, each on a path of its own."""
    listed = {expression: group["group"] for group in POLICY["paths"] for expression in group["patterns"] + group["absent"]}
    assert len(listed) == 40 and set(SAMPLE) == set(listed)  # a new expression needs its path here, and a dropped one leaves
    absent = {expression for group in POLICY["paths"] for expression in group["absent"]}
    for expression, path in SAMPLE.items():
        assert re.search(expression, path), (expression, path)
        assert _group_by_the_copy_alone(POLICY, path) == review.group_of(CONTROL, path) == listed[expression], path
        if TRACKED is not None:  # an `absent` path is one the repository does not have, and the others it does
            assert (path in TRACKED) is (expression not in absent), path
    for group in POLICY["paths"]:
        for path in group["files"]:
            assert _group_by_the_copy_alone(POLICY, path) == review.group_of(CONTROL, path) == group["group"], path


@in_a_checkout
def test_every_tracked_path_reads_the_same_from_the_copy_as_from_the_register():
    different = [path for path in TRACKED if _group_by_the_copy_alone(POLICY, path) != review.group_of(CONTROL, path)]
    assert different == []
    assert sum(1 for path in TRACKED if _group_by_the_copy_alone(POLICY, path)) == sum(
        1 for path in TRACKED if review.group_of(CONTROL, path)
    )


def _altered(change, redigest: bool = False) -> str:
    policy = json.loads(review.POLICY.read_text())
    change(policy)
    if redigest:
        policy["digest"] = _digest(policy)
    return json.dumps(policy, indent=2, ensure_ascii=True) + "\n"


ALTERED = {
    "a group gone": lambda policy: policy["paths"].pop(),
    "an expression loosened": lambda policy: policy["paths"][1]["patterns"].__setitem__(0, r"^\.github/workflows/"),
    "an absent expression gone": lambda policy: policy["paths"][5]["absent"].pop(0),
    "an exact file gone": lambda policy: policy["paths"][1]["files"].pop(),
    "the first group moved last": lambda policy: policy["paths"].append(policy["paths"].pop(0)),
    "another approver": lambda policy: policy["approvers"].append({"login": "someone", "id": 7}),
    "a count changed": lambda policy: policy["counts"].__setitem__("expressions", 39),
    "another schema": lambda policy: policy.__setitem__("schema", 2),
    "another control": lambda policy: policy.__setitem__("control", "PR-12"),
    "another source": lambda policy: policy.__setitem__("source", "docs/other.yml"),
    "a field added": lambda policy: policy.__setitem__("note", "x"),
}
NOT_THE_TEXT = [None, "", "not json", "{}", review.POLICY.read_text().rstrip("\n"), review.POLICY.read_text() + "\n"]


@pytest.mark.parametrize("text", [*(_altered(change) for change in ALTERED.values()), *NOT_THE_TEXT], ids=[*ALTERED, *range(6)])
def test_a_copy_out_of_step_is_reported_from_a_checkout_and_decides_no_verdict(monkeypatch, tmp_path, github, capsys, text):
    """The register decides every verdict. The copy is an export: the self-test and this suite are what hold it in step."""
    if text is not None:
        (tmp_path / "policy.json").write_text(text)
    monkeypatch.setattr(review, "POLICY", tmp_path / "policy.json")
    words = "is missing; `" if text is None else "does not match docs/controls.yml; `"
    assert words in review.policy_problem(CONTROL)
    assert review.self_test() == 1
    (said,) = capsys.readouterr().out.splitlines()
    assert said.startswith("self-test: the JSON copy of the list, .github/outside-review-policy.json, ") and words in said
    assert "`.github/scripts/check_outside_review.py --policy > .github/outside-review-policy.json` writes it" in said
    # and a pull request from a fork is judged as it would be with the copy in step
    github["files"] = [_file("README.md")]
    assert review.run(_event()) == 0
    github["files"] = [_file("backend/uv.lock")]
    assert review.run(_event()) == 1
    assert "Files: backend/uv.lock (dependencies and their lockfiles). " in _refused(capsys)


@pytest.mark.parametrize("what", ALTERED)
def test_a_reader_holding_only_the_copy_can_tell_it_is_not_whole(what):
    """What the counts and the digest are for: a tool without the register still knows a cut or hand-altered copy."""
    assert _whole(json.loads(review.POLICY.read_text()))
    assert not _whole(json.loads(_altered(ALTERED[what])))


@pytest.mark.parametrize("what", ["another schema", "another control", "another source"])
def test_a_reader_expects_the_schema_the_control_and_the_source_whatever_the_digest_says(what):
    assert not _whole(json.loads(_altered(ALTERED[what], redigest=True)))


def test_the_digest_is_not_a_signature():
    """Whoever can write the copy can write its digest, so a copy altered with care is whole by its own test.

    That is the digest's limit, and why the copy is held to the register word for word: this is the comparison that
    catches it.
    """
    careful = _altered(ALTERED["an expression loosened"], redigest=True)
    assert _whole(json.loads(careful))
    assert careful != review.policy_text(CONTROL)


# ---- the workflow that runs it ----------------------------------------------------------


def _triggers(path: Path):
    """A workflow's `on:`. YAML 1.1 reads that bare key as the boolean true, which is how PyYAML hands it back."""
    doc = yaml.safe_load(path.read_text())
    return doc.get("on", doc.get(True))


def test_one_workflow_runs_beside_a_pull_request_with_this_repositorys_own_standing():
    """`pull_request_target` runs main's copy with main's token and secrets in reach, beside a contributor's pull request.

    That is what lets this check name its own list, and it is the one trigger where running the pull request's code would
    hand that standing to whoever wrote it. So one workflow has it, and the next test holds that workflow to reading only.
    """
    using = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        on = _triggers(path)
        if "pull_request_target" in ([on] if isinstance(on, str) else on or ()):
            using.append(path.name)
    assert using == [WORKFLOW.name]


def _is_the_workflow(text: str) -> bool:
    """Whether a workflow's text is the one workflow this check runs from, key for key.

    The whole document is compared, not a list of things to look for: a key this does not name is a key the workflow
    may not have, whether it switches the job off, lets it fail, or has something else run in the script's place.
    """
    doc = yaml.safe_load(text)
    try:
        pin = doc["jobs"]["outside-review"]["steps"][0]["uses"]
    except (KeyError, IndexError, TypeError):
        return False
    only = {
        "name": "Outside review",
        # every pull request into main, when it opens, reopens, gains a commit or is pointed at main
        True: {"pull_request_target": {"branches": ["main"], "types": ["opened", "reopened", "synchronize", "edited"]}},
        "permissions": {"contents": "read", "pull-requests": "read"},  # it reads, and can write nothing
        "jobs": {
            "outside-review": {
                "name": "Outside review",  # the context a ruleset would require
                "runs-on": "ubuntu-latest",
                "timeout-minutes": 5,
                "steps": [
                    # No `ref` and no `repository`: on this trigger the default checkout is main, and that is all the job holds.
                    {"uses": pin, "with": {"persist-credentials": False}},
                    {
                        "name": "Listed paths in a pull request from a fork (PR-11)",
                        "env": {"GH_TOKEN": "${{ github.token }}"},
                        "run": ".github/scripts/check_outside_review.py",
                    },
                ],
            }
        },
    }
    pinned = isinstance(pin, str) and re.fullmatch(r"actions/checkout@[0-9a-f]{40}", pin) is not None
    # The token is the only expression in the file, comments included: nothing a contributor wrote is interpolated.
    return doc == only and pinned and re.findall(r"\$\{\{(.*?)\}\}", text) == [" github.token "] and "secrets." not in text


def test_the_workflow_reads_the_pull_request_and_runs_nothing_of_it():
    text = WORKFLOW.read_text()
    assert _is_the_workflow(text)
    assert _is_the_workflow(yaml.safe_dump(yaml.safe_load(text)))  # and written out again, which is how the next test alters it


def _job(doc: dict) -> dict:
    return doc["jobs"]["outside-review"]


STRAYS = {
    "the job switched off": lambda doc: _job(doc).__setitem__("if", False),
    "the job allowed to fail": lambda doc: _job(doc).__setitem__("continue-on-error", True),
    "a shell for the job that runs something else": lambda doc: _job(doc).__setitem__("defaults", {"run": {"shell": "echo {0}"}}),
    "a shell for the workflow that runs something else": lambda doc: doc.__setitem__("defaults", {"run": {"shell": "echo {0}"}}),
    "the step switched off": lambda doc: _job(doc)["steps"][1].__setitem__("if", False),
    "the step allowed to fail": lambda doc: _job(doc)["steps"][1].__setitem__("continue-on-error", True),
    "a shell for the step that runs something else": lambda doc: _job(doc)["steps"][1].__setitem__("shell", "echo {0}"),
    "the step run from another folder": lambda doc: _job(doc)["steps"][1].__setitem__("working-directory", "docs"),
    "a failure swallowed in the command": lambda doc: _job(doc)["steps"][1].__setitem__(
        "run", ".github/scripts/check_outside_review.py || true"
    ),
    "another command": lambda doc: _job(doc)["steps"][1].__setitem__("run", "echo .github/scripts/check_outside_review.py"),
    "another interpreter on the path": lambda doc: doc.__setitem__("env", {"PATH": "/tmp/bin"}),
    "the same for the job": lambda doc: _job(doc).__setitem__("env", {"PATH": "/tmp/bin"}),
    "the pull request checked out": lambda doc: _job(doc)["steps"][0]["with"].__setitem__("ref", "refs/pull/1/head"),
    "the token left in the checkout": lambda doc: _job(doc)["steps"][0]["with"].__setitem__("persist-credentials", True),
    "a step before the check": lambda doc: _job(doc)["steps"].insert(1, {"run": "exit 0"}),
    "the check taken out": lambda doc: _job(doc)["steps"].pop(),
    "a second job": lambda doc: doc["jobs"].__setitem__("other", {"runs-on": "ubuntu-latest", "steps": [{"run": "true"}]}),
    "the job in a container": lambda doc: _job(doc).__setitem__("container", "python:3"),
    "a token that can write": lambda doc: doc["permissions"].__setitem__("contents", "write"),
    "a permission of the job's own": lambda doc: _job(doc).__setitem__("permissions", {"contents": "write"}),
    "another trigger beside it": lambda doc: doc[True].__setitem__("pull_request", {}),
    "an event it no longer runs on": lambda doc: doc[True]["pull_request_target"]["types"].remove("synchronize"),
    "another branch": lambda doc: doc[True]["pull_request_target"].__setitem__("branches", ["release"]),
    "an action that is not pinned": lambda doc: _job(doc)["steps"][0].__setitem__("uses", "actions/checkout@v7"),
    "another name for the check": lambda doc: _job(doc).__setitem__("name", "Outside review (2)"),
    "a second expression": lambda doc: _job(doc)["steps"][1]["env"].__setitem__(
        "TITLE", "${{ github.event.pull_request.title }}"
    ),
    "a secret": lambda doc: _job(doc)["steps"][1]["env"].__setitem__("GH_TOKEN", "${{ secrets.RELEASE_TOKEN }}"),
}


@pytest.mark.parametrize("what", STRAYS)
def test_a_workflow_that_differs_in_any_key_is_not_this_one(what):
    doc = copy.deepcopy(yaml.safe_load(WORKFLOW.read_text()))
    STRAYS[what](doc)
    assert not _is_the_workflow(yaml.safe_dump(doc))


def test_the_script_is_a_file_the_workflow_can_run_by_name():
    """The step names the file and no interpreter, so the file names its own and is marked to run."""
    assert SCRIPT.read_text().startswith("#!/usr/bin/env python3\n")
    assert os.access(SCRIPT, os.X_OK)


def test_the_register_says_active_only_while_the_workflow_is_there():
    assert (CONTROL["status"] == "active") == WORKFLOW.exists()

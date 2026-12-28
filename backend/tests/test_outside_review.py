"""PR-11's outside review check, .github/scripts/check_outside_review.py: planted pull requests, and the list against the tree."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("check_outside_review", ROOT / ".github" / "scripts" / "check_outside_review.py")
review = sys.modules["check_outside_review"] = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)
TRACKED = shutil.which("git") and subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True)

HERE, FORK = "LoonSecIO/LoonInspect", "someone/LoonInspect"
HEAD, EARLIER, BASE = "a" * 40, "b" * 40, "c" * 40
OWNER = {"login": "PazDak", "id": 18309415}
STRANGER = {"login": "someone", "id": 7}
CONTROL = review.load_control()
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "outside-review.yml"
SERVER = "the server's sign-in, permissions, secrets and outbound connections"
SETTINGS = "the checks and the repository's settings"


def _event(head_repo: str | None = FORK, head: str = HEAD, author: dict = STRANGER) -> dict:
    return {
        "pull_request": {
            "number": 1375,
            "user": author,
            "head": {"sha": head, "repo": {"full_name": head_repo} if head_repo else None},
            "base": {"ref": "main", "repo": {"full_name": HERE}},
        }
    }


def _file(name: str, was: str | None = None, status: str | None = None) -> dict:
    return {"filename": name, "previous_filename": was, "status": status or ("renamed" if was else "modified")}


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


@pytest.mark.skipif(not TRACKED or TRACKED.returncode, reason="lists the tracked files with git")
def test_every_line_of_the_list_names_something_in_the_tree():
    """A rename that leaves a line behind would have the check say nothing where it should speak; this is where it is caught."""
    tracked = [path for path in TRACKED.stdout.split("\0") if path]
    assert review.register_problems(CONTROL, tracked) == []
    listed = sum(1 for path in tracked if review.group_of(CONTROL, path))
    assert 0 < listed < len(tracked) / 3  # a list of where to look, not most of the repository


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


def test_a_tracked_name_in_a_report_on_the_list_is_printed_as_one_plain_line(monkeypatch, capsys):
    """A tracked file's name is whatever its committer typed, and the self-test prints it; it is shown as a changed file's is."""
    hostile = ".claude/x\n::error::forged ##[add-mask]y"
    control = {"paths": [{"group": "g", "absent": [r"^\.claude/"]}]}
    (line,) = review.register_problems(control, [hostile])
    assert "\n" not in line and "::" not in line and "##" not in line and "is tracked; move the line" in line

    def listing(command, **_):
        return SimpleNamespace(stdout="\0".join(["kept.py", hostile]) + "\0")

    monkeypatch.setattr(review, "read_control", lambda: control)
    monkeypatch.setattr(review, "policy_problem", lambda control, path=None: None)  # this test plants a list, not its copy
    monkeypatch.setattr(review.subprocess, "run", listing)
    assert review.self_test() == 1
    (printed,) = capsys.readouterr().out.splitlines()
    assert printed.startswith("self-test: group `g`:") and "::" not in printed and "##" not in printed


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
        ("CLAUDE.md", True),
        ("backend/CLAUDE.md", True),
        (".claude/settings.json", True),
        (".mcp.json", True),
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
        ("backend/requirements-dev.txt", True),
        # the file a tool reads in place of a listed one, added beside it
        ("frontend/npm-shrinkwrap.json", True),
        ("backend/pytest.ini", True),
        ("backend/ruff.toml", True),
        ("frontend/vite.config.ts", True),
        ("frontend/vite.config.js", True),
        ("frontend/vite.config.mts", True),
        ("frontend/vitest.config.mjs", True),
        ("frontend/eslint.config.cjs", True),
        ("frontend/tsconfig.json", True),
        ("frontend/tsconfig.app.json", True),
        ("frontend/index.html", True),
        ("frontend/postcss.config.js", True),
        ("frontend/.postcssrc.json", True),
        ("backend/migrations/versions/0001_x.py", True),
        ("backend/alembic.ini", True),
        ("backend/scripts/splunk_stand_in.py", True),
        ("backend/app/core/egress.py", True),
        ("backend/app/mdm/credentials.py", True),
        ("backend/app/api/passkeys.py", True),
        ("backend/app/core/a_new_token_store.py", True),
        ("backend/tests/test_base_url_egress.py", True),
        ("backend/app/core/tenancy.py", True),
        ("backend/app/main.py", True),
        # modules that settle by their own code who a caller is or what a caller may do
        ("backend/app/api/accounts.py", True),
        ("backend/app/api/shell.py", True),
        ("backend/app/api/webhooks.py", True),
        ("backend/app/mcp/server.py", True),
        # what an ordinary contribution changes
        ("README.md", False),
        ("docs/troubleshooting.md", False),
        ("docs/BRANCHING.md", False),
        ("frontend/src/features/ai/AppleRequirements.tsx", False),
        ("frontend/src/features/ai/AppleRequirements.test.tsx", False),
        ("frontend/src/main.tsx", False),
        ("frontend/src/index.html", False),
        ("backend/app/core/vuln.py", False),
        ("backend/app/api/devices.py", False),
        ("backend/tests/test_devices.py", False),
        ("backend/tests/snapshots/openapi.json", False),
        ("docs/package.json.md", False),
        ("backend/app/core/main.py", False),
    ],
)
def test_the_list_reads_a_path(path, listed):
    assert bool(review.group_of(CONTROL, path)) is listed


def test_the_register_is_refused_in_words_when_it_is_not_in_shape(tmp_path):
    def refused(control: dict | None) -> str:
        body = {"controls": [control] if control else []}
        (tmp_path / "controls.yml").write_text(yaml.safe_dump(body))
        with pytest.raises(review.Unreadable) as caught:
            review.load_control(tmp_path / "controls.yml")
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
        review.load_control(tmp_path / "controls.yml")
    with pytest.raises(review.Unreadable, match="could not be read"):
        review.load_control(tmp_path / "absent.yml")


def test_the_message_points_at_a_section_that_exists():
    place, heading = review.WHERE.split(" › ")
    assert f"\n## {heading}\n" in (ROOT / place).read_text()


# ---- the verdict -----------------------------------------------------------------------


def test_a_pull_request_from_this_repository_passes_without_the_register_or_github(monkeypatch, github, capsys):
    """No pull request can mend this check for itself, so one from here must pass whatever state the register is in."""
    monkeypatch.setattr(review, "load_control", lambda: pytest.fail("the register was opened"))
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
    assert "::error" not in out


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
    assert f"({HEAD[:12]})" in said and "a later push needs a new approval" in said
    assert "`gh run rerun 4242`" in said and "CONTRIBUTING.md › Pull requests from a fork" in said
    assert "frontend/src/App.tsx" not in said


def test_the_owners_approval_of_this_commit_passes(github, capsys):
    github["files"] = [_file("backend/uv.lock")]
    github["reviews"] = [_review("COMMENTED"), _review("APPROVED"), _review("COMMENTED"), _review("PENDING")]
    assert review.run(_event()) == 0
    out = capsys.readouterr().out
    assert "listed: backend/uv.lock" in out and "PR-11: ok: PazDak approved this commit" in out


@pytest.mark.parametrize(
    ("reviews", "stands"),
    [
        ([], "PazDak has not approved this commit"),
        ([_review("COMMENTED")], "PazDak has not approved this commit"),
        (
            [_review("APPROVED", EARLIER)],
            f"PazDak approved an earlier commit ({EARLIER[:12]}), and this commit needs its own approval",
        ),
        ([_review("APPROVED"), _review("CHANGES_REQUESTED")], "PazDak asked for changes"),
        ([_review("DISMISSED")], "PazDak's approval was dismissed"),
        ([_review("APPROVED", user=STRANGER)], "PazDak has not approved this commit"),
        ([_review("APPROVED", user=None)], "PazDak has not approved this commit"),  # an account that no longer exists
        ([_review("APPROVED", user={"login": None, "id": None})], "PazDak has not approved this commit"),
        ([_review("APPROVED", commit=None)], "PazDak approved an earlier commit, and this commit needs its own approval"),
    ],
)
def test_anything_short_of_the_owners_approval_of_this_commit_does_not_pass(github, capsys, reviews, stands):
    github["files"], github["reviews"] = [_file("backend/migrations/versions/0200_x.py")], reviews
    assert review.run(_event()) == 1
    assert f"Where it stands: {stands}." in capsys.readouterr().out


def test_an_approval_after_a_request_for_changes_is_the_one_that_stands(github):
    github["files"] = [_file("Dockerfile")]
    github["reviews"] = [_review("CHANGES_REQUESTED"), _review("APPROVED", EARLIER), _review("APPROVED")]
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
        (
            _file("macos/scripts/notarize.sh", status="removed"),
            "macos/scripts/notarize.sh (the Mac app, its build, signing and update feed)",
        ),
    ],
)
def test_a_file_moved_or_removed_is_listed_by_every_listed_name_it_had(github, capsys, moved, line):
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
    monkeypatch.setattr(review, "load_control", lambda: second)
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


@pytest.mark.parametrize(
    ("row", "why"),
    [
        ({"filename": None, "previous_filename": None, "status": "modified"}, "a changed file without its name"),
        ({"filename": "", "previous_filename": None, "status": "modified"}, "a changed file without its name"),
        ({"filename": 7, "previous_filename": None, "status": "modified"}, "a changed file without its name"),
        ("README.md", "a changed file without its name"),
        ({"filename": "docs/a.md", "previous_filename": None, "status": None}, "a changed file without saying how it changed"),
        ({"filename": "docs/a.md", "previous_filename": None, "status": "renamed"}, "a renamed file without the name it had"),
        (
            {"filename": "docs/a.md", "previous_filename": "", "status": "renamed"},
            "a changed file whose earlier name is not text",
        ),
        (
            {"filename": "docs/a.md", "previous_filename": 7, "status": "modified"},
            "a changed file whose earlier name is not text",
        ),
    ],
)
def test_a_file_row_the_check_cannot_read_fails_it(github, capsys, row, why):
    """The count of rows says nothing about what is in them: a row with no name would have counted as a file that was read."""
    github["files"] = [_file("docs/b.md"), row]
    assert review.run(_event()) == 1
    assert f"so it does not pass: GitHub listed {why}" in _refused(capsys)


def test_one_file_listed_twice_does_not_stand_in_for_another(github, capsys):
    github["files"] = [_file("docs/a.md"), _file("docs/a.md")]
    assert review.run(_event()) == 1
    assert "GitHub listed one changed file twice" in _refused(capsys)


@pytest.mark.parametrize(
    ("later", "why"),
    [
        (_review(None), "a review in a state this check does not know"),
        (_review("REJECTED"), "a review in a state this check does not know"),
        (_review("COMMENTED", user=STRANGER) | {"state": 7}, "a review in a state this check does not know"),
        ("APPROVED", "a review in a state this check does not know"),
        (_review("COMMENTED", user="PazDak"), "a review without saying whose it is"),
        (_review("COMMENTED", user={"login": "PazDak"}), "a review without saying whose it is"),
        (_review("COMMENTED", user={"login": "PazDak", "id": "18309415"}), "a review without saying whose it is"),
    ],
)
def test_a_review_the_check_cannot_read_never_leaves_an_earlier_approval_standing(github, capsys, later, why):
    github["files"], github["reviews"] = [_file("backend/uv.lock")], [_review("APPROVED"), later]
    assert review.run(_event()) == 1
    assert f"so it does not pass: GitHub listed {why}" in _refused(capsys)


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
    assert f"this run read commit {HEAD[:12]}, and the pull request has moved to {EARLIER[:12]}" in _refused(capsys)


@pytest.mark.parametrize(
    "pulls",
    [
        [{"changed_files": 2}, {"changed_files": 1}],  # the count the list is held to is the later one; the earlier differed
        [{"base": "main"}, {"base": "release"}],
        [{"base_sha": BASE}, {"base_sha": EARLIER}],
    ],
)
def test_a_pull_request_that_changed_under_one_head_while_it_was_read_fails_this_run(github, capsys, pulls):
    """Pointing a pull request at another branch changes its files and leaves its head commit where it was."""
    github["files"], github["pulls"] = [_file("README.md")], pulls
    assert review.run(_event()) == 1
    assert "the pull request changed while it was being read" in _refused(capsys)


def test_a_run_started_for_one_base_branch_does_not_judge_another(github, capsys):
    github["files"], github["pulls"] = [_file("README.md")], [{"base": "release"}] * 2
    assert review.run(_event()) == 1
    assert "this run was started for a pull request into `main`, and the pull request now points at another branch" in _refused(
        capsys
    )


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

    monkeypatch.setattr(review, "load_control", broken)
    github["files"] = [_file("README.md")]
    assert review.run(_event()) == 1
    assert "outside-review: this pull request comes from a fork" in capsys.readouterr().out


def test_an_event_without_a_pull_request_is_an_error_not_a_pass(monkeypatch, tmp_path, capsys):
    whole = _event()["pull_request"]
    bodies = [
        "{}",
        "not json",
        json.dumps({"pull_request": {**whole, "head": {"sha": 1}}}),
        json.dumps({"pull_request": {**whole, "base": {"repo": {"full_name": HERE}}}}),  # no base branch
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
    assert f"listed: {shown} (the Mac app" in lines[1]


@pytest.mark.parametrize("name", HOSTILE)
def test_a_file_name_cannot_start_a_line_or_a_workflow_command(github, capsys, name):
    github["files"] = [_file(name)]
    assert review.run(_event()) == 1
    _one_plain_line_each(capsys.readouterr().out.splitlines(), name)


@pytest.mark.parametrize("name", HOSTILE)
def test_a_file_name_arrives_whole_through_the_reader_that_asks_github(monkeypatch, capsys, name):
    """The same names, this time through `gh`'s output as text: one JSON object to a line, the name's own characters raw in it.

    A name may hold a character that ends a line for `str.splitlines` and not for JSON (U+0085, U+2028). Read whole, such a
    name is listed like any other; split there, the pull request could never be read.
    """
    answers = {
        "pulls/1375": [{"head": HEAD, "base": "main", "base_sha": BASE, "changed_files": 2}],
        "pulls/1375/files?per_page=100": [_file(name), _file("docs/ordinary.md")],
        "pulls/1375/reviews?per_page=100": [_review("COMMENTED", user=STRANGER)],
    }

    def gh(command, **_):
        assert command[:3] == ["gh", "api", "--paginate"]
        rows = answers[command[3].removeprefix(f"repos/{HERE}/")]
        return SimpleNamespace(stdout="".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

    monkeypatch.setattr(review.subprocess, "run", gh)
    assert review.read_files(HERE, 1375) == answers["pulls/1375/files?per_page=100"]
    assert review.run(_event()) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"read: 2 changed files, 1 reviews, at commit {HEAD[:12]}"
    _one_plain_line_each(lines, name)


# ---- the list as JSON, for a tool that does not read YAML -----------------------------------

POLICY = json.loads(review.POLICY.read_text())
# One path for every expression in the list, so each of them is read once from the register and once from the copy.
# The first twenty are files the repository has. The last sixteen are the `absent` ones: files it does not have, as one
# would arrive.
SAMPLE = {
    r"^\.github/": ".github/workflows/ci.yml",
    r"^docs/controls\.yml$": "docs/controls.yml",
    r"^\.githooks/": ".githooks/pre-commit",
    r"(^|/)(CLAUDE|AGENTS)\.md$": "AGENTS.md",
    r"^(CONTRIBUTING|SECURITY)\.md$": "SECURITY.md",
    r"^LICENSE$": "LICENSE",
    r"^macos/": "macos/scripts/notarize.sh",
    r"^ops/": "ops/aws/pod.template.yml",
    r"(^|/)Dockerfile[^/]*$": "tests/browser/Dockerfile",
    r"^\.dockerignore$": ".dockerignore",
    r"(^|/)(docker-)?compose[^/]*\.ya?ml$": "docker-compose.pull.yml",
    r"(^|/)package(-lock)?\.json$": "frontend/package-lock.json",
    r"^backend/(pyproject\.toml|uv\.lock|\.python-version)$": "backend/uv.lock",
    r"^frontend/(vite|vitest|eslint)\.config\.[cm]?[jt]s$": "frontend/vite.config.ts",
    r"^frontend/tsconfig[^/]*\.json$": "frontend/tsconfig.json",
    r"^frontend/index\.html$": "frontend/index.html",
    r"^backend/migrations/": "backend/migrations/env.py",
    r"^backend/alembic\.ini$": "backend/alembic.ini",
    r"(^|/)scripts/": "backend/scripts/splunk_stand_in.py",
    r"^backend/(app|tests)/.*(auth|egress|credential|secret|crypto|token|passkey|permission|security|tls|rekey|mfa)[^/]*$": (
        "backend/app/core/egress.py"
    ),
    r"(^|/)\.gitattributes$": "frontend/.gitattributes",
    r"^\.gitmodules$": ".gitmodules",
    r"^(docs/)?CODEOWNERS$": "docs/CODEOWNERS",
    r"^\.(claude|codex|cursor|gemini|agents)/": ".claude/settings.json",
    r"(^|/)GEMINI\.md$": "GEMINI.md",
    r"(^|/)\.mcp\.json$": ".mcp.json",
    r"(^|/)npm-shrinkwrap\.json$": "frontend/npm-shrinkwrap.json",
    r"^backend/(\.?pytest\.ini|tox\.ini|setup\.cfg|\.?ruff\.toml)$": "backend/pytest.ini",
    r"(^|/)\.npmrc$": "frontend/.npmrc",
    r"(^|/)\.yarnrc(\.yml)?$": ".yarnrc.yml",
    r"(^|/)(yarn\.lock|pnpm-lock\.yaml)$": "frontend/pnpm-lock.yaml",
    r"(^|/)uv\.toml$": "backend/uv.toml",
    r"(^|/)pip\.conf$": "pip.conf",
    r"(^|/)requirements[^/]*\.txt$": "backend/requirements-dev.txt",
    r"^frontend/vitest\.workspace\.[^/]+$": "frontend/vitest.workspace.ts",
    r"^frontend/(postcss\.config\.[cm]?[jt]s|\.postcssrc[^/]*)$": "frontend/.postcssrc.json",
}


def _group_by_the_copy_alone(policy: dict, path: str) -> str | None:
    """How a tool holding only the JSON reads a path: nothing of the script and nothing of the register."""
    for group in policy["paths"]:
        if path in group["files"] or any(re.search(expression, path) for expression in group["patterns"] + group["absent"]):
            return group["group"]
    return None


def _whole(policy: dict) -> bool:
    """The copy's test of itself, as a reader with only the standard library runs it: count again, hash again."""
    held = {"approvers": policy["approvers"], "paths": policy["paths"]}
    spelled = json.dumps(held, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    counted = {
        "groups": len(policy["paths"]),
        "expressions": sum(len(group["patterns"]) + len(group["absent"]) for group in policy["paths"]),
        "files": sum(len(group["files"]) for group in policy["paths"]),
    }
    return policy["schema"] == 1 and policy["counts"] == counted and policy["digest"] == hashlib.sha256(spelled).hexdigest()


def test_the_copy_is_the_register_entry_word_for_word(capsys):
    assert review.POLICY.read_text() == review.policy_text(review.read_control())
    assert review.policy_problem(CONTROL) is None
    assert review.main(["--policy"]) == 0  # the command that writes it writes exactly this
    assert capsys.readouterr().out == review.POLICY.read_text()


def test_the_copy_holds_all_nine_groups_and_thirty_six_expressions():
    """Pinned, so a group or an expression cannot leave both files at once unnoticed: a change to the list changes these."""
    assert POLICY["schema"] == 1 and POLICY["control"] == "PR-11" and POLICY["source"] == "docs/controls.yml"
    assert POLICY["counts"] == {"groups": 9, "expressions": 36, "files": 19}
    assert sum(len(group["patterns"]) for group in POLICY["paths"]) == 20
    assert sum(len(group["absent"]) for group in POLICY["paths"]) == 16
    assert POLICY["approvers"] == CONTROL["approvers"] == [OWNER]
    assert [group["group"] for group in POLICY["paths"]] == [group["group"] for group in CONTROL["paths"]]
    for copied, registered in zip(POLICY["paths"], CONTROL["paths"], strict=True):
        assert set(copied) == {"group", "patterns", "files", "absent"}
        for kind in ("patterns", "files", "absent"):  # line for line and in the register's order
            assert copied[kind] == registered.get(kind, []), (copied["group"], kind)
    assert _whole(POLICY)


def test_every_expression_reads_the_same_from_the_copy_as_from_the_register():
    """All thirty-six, the sixteen for absent files among them, each on a path of its own."""
    listed = {expression: group["group"] for group in POLICY["paths"] for expression in group["patterns"] + group["absent"]}
    assert len(listed) == 36 and set(SAMPLE) == set(listed)  # a new expression needs its path here, and a dropped one leaves
    absent = {expression for group in POLICY["paths"] for expression in group["absent"]}
    for expression, path in SAMPLE.items():
        assert re.search(expression, path), (expression, path)
        assert _group_by_the_copy_alone(POLICY, path) == review.group_of(CONTROL, path) == listed[expression], path
        if TRACKED and not TRACKED.returncode:  # an `absent` path is one the repository does not have, and the others it does
            assert (path in TRACKED.stdout.split("\0")) is (expression not in absent), path
    for group in POLICY["paths"]:
        for path in group["files"]:
            assert _group_by_the_copy_alone(POLICY, path) == review.group_of(CONTROL, path) == group["group"], path


@pytest.mark.skipif(not TRACKED or TRACKED.returncode, reason="lists the tracked files with git")
def test_every_tracked_path_reads_the_same_from_the_copy_as_from_the_register():
    tracked = [path for path in TRACKED.stdout.split("\0") if path]
    different = [path for path in tracked if _group_by_the_copy_alone(POLICY, path) != review.group_of(CONTROL, path)]
    assert different == []
    assert sum(1 for path in tracked if _group_by_the_copy_alone(POLICY, path)) == sum(
        1 for path in tracked if review.group_of(CONTROL, path)
    )


def _altered(change) -> str:
    policy = json.loads(review.POLICY.read_text())
    change(policy)
    return json.dumps(policy, indent=2, ensure_ascii=True) + "\n"


ALTERED = {
    "a group gone": lambda policy: policy["paths"].pop(),
    "an expression loosened": lambda policy: policy["paths"][0]["patterns"].__setitem__(0, r"^\.github/workflows/"),
    "an absent expression gone": lambda policy: policy["paths"][4]["absent"].pop(0),
    "an exact file gone": lambda policy: policy["paths"][8]["files"].pop(),
    "another approver": lambda policy: policy["approvers"].append({"login": "someone", "id": 7}),
    "a count changed": lambda policy: policy["counts"].__setitem__("expressions", 35),
    "another schema": lambda policy: policy.__setitem__("schema", 2),
}


@pytest.mark.parametrize("what", ALTERED)
def test_a_copy_that_differs_from_the_register_holds_an_outside_pull_request(monkeypatch, tmp_path, github, capsys, what):
    """Two versions of the list is no list: the check cannot say which was agreed, so it reads neither."""
    (tmp_path / "policy.json").write_text(_altered(ALTERED[what]))
    monkeypatch.setattr(review, "POLICY", tmp_path / "policy.json")
    assert "does not match docs/controls.yml" in review.policy_problem(CONTROL)
    github["files"] = [_file("README.md")]  # nothing listed, and still not passed: the list it would be held to is in doubt
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert (
        "so it does not pass: the machine-readable copy of the list, .github/outside-review-policy.json, does not match" in said
    )
    assert "`.github/scripts/check_outside_review.py --policy > .github/outside-review-policy.json` writes it again" in said
    assert review.run(_event(head_repo=HERE)) == 0  # the pull request that mends it comes from here, and is not held


@pytest.mark.parametrize(
    "text", [None, "", "not json", "{}", review.POLICY.read_text().rstrip("\n"), review.POLICY.read_text() + "\n"]
)
def test_a_copy_that_is_missing_or_not_the_exact_text_holds_too(monkeypatch, tmp_path, github, capsys, text):
    if text is not None:
        (tmp_path / "policy.json").write_text(text)
    monkeypatch.setattr(review, "POLICY", tmp_path / "policy.json")
    github["files"] = [_file("README.md")]
    assert review.run(_event()) == 1
    said = _refused(capsys)
    assert ("is missing; `" if text is None else "does not match docs/controls.yml; `") in said
    assert review.self_test() == 1  # and the self-test says the same from a checkout
    assert ".github/outside-review-policy.json" in capsys.readouterr().out
    with pytest.raises(review.Unreadable):
        review.load_control()


@pytest.mark.parametrize("what", ALTERED)
def test_a_reader_holding_only_the_copy_can_tell_it_is_not_whole(what):
    """What the copy's own counts and digest are for: a tool without the register still knows a cut or altered copy."""
    assert _whole(json.loads(review.POLICY.read_text()))
    assert not _whole(json.loads(_altered(ALTERED[what])))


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


def test_the_workflow_reads_the_pull_request_and_runs_nothing_of_it():
    text = WORKFLOW.read_text()
    doc = yaml.safe_load(text)
    # every pull request into main, when it opens, reopens, gains a commit or is pointed at main
    assert _triggers(WORKFLOW) == {
        "pull_request_target": {"branches": ["main"], "types": ["opened", "reopened", "synchronize", "edited"]}
    }
    assert doc["permissions"] == {"contents": "read", "pull-requests": "read"}  # it reads, and can write nothing
    (job,) = doc["jobs"].values()
    assert job["name"] == "Outside review"  # the context a ruleset would require
    assert "permissions" not in job and "container" not in job and "services" not in job
    checkout, check = job["steps"]
    # No `ref` and no `repository`: on this trigger the default checkout is main, and that is all this job may hold.
    assert checkout["uses"].startswith("actions/checkout@") and checkout["with"] == {"persist-credentials": False}
    assert check["run"] == ".github/scripts/check_outside_review.py"
    assert check["env"] == {"GH_TOKEN": "${{ github.token }}"}
    # The token is the only expression in the file, comments included: nothing a contributor wrote is interpolated.
    assert re.findall(r"\$\{\{(.*?)\}\}", text) == [" github.token "]
    assert "secrets." not in text


def test_the_register_says_active_only_while_the_workflow_is_there():
    assert (CONTROL["status"] == "active") == WORKFLOW.exists()

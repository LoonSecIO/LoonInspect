"""PR-11's outside review check, .github/scripts/check_outside_review.py: planted pull requests, and the list against the tree."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("check_outside_review", ROOT / ".github" / "scripts" / "check_outside_review.py")
review = sys.modules["check_outside_review"] = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)
TRACKED = shutil.which("git") and subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True)

HERE, FORK = "LoonSecIO/LoonInspect", "someone/LoonInspect"
HEAD, EARLIER = "a" * 40, "b" * 40
OWNER = {"login": "PazDak", "id": 18309415}
STRANGER = {"login": "someone", "id": 7}
CONTROL = review.load_control()


def _event(head_repo: str | None = FORK, head: str = HEAD) -> dict:
    return {
        "pull_request": {
            "number": 1375,
            "head": {"sha": head, "repo": {"full_name": head_repo} if head_repo else None},
            "base": {"repo": {"full_name": HERE}},
        }
    }


def _file(name: str, was: str | None = None) -> dict:
    return {"filename": name, "previous_filename": was}


def _review(state: str, commit: str = HEAD, user: dict | None = None) -> dict:
    return {"state": state, "commit_id": commit, "user": user or OWNER}


@pytest.fixture
def github(monkeypatch):
    """What GitHub would answer, held in a dict a test fills in; `gone` names a read that fails."""
    said = {"files": [], "reviews": [], "heads": [HEAD, HEAD], "counted": None, "gone": None, "asked": []}

    def read_pull(repo, number):
        said["asked"].append("pull")
        counted = len(said["files"]) if said["counted"] is None else said["counted"]
        return {"head": said["heads"][min(said["asked"].count("pull"), 2) - 1], "changed_files": counted}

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


@pytest.mark.parametrize(
    ("path", "listed"),
    [
        (".github/workflows/ci.yml", True),
        (".github/scripts/check_policy.py", True),
        ("docs/controls.yml", True),
        (".githooks/pre-commit", True),
        (".gitattributes", True),
        ("frontend/.gitattributes", True),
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
        ("tests/browser/compose.yml", True),
        ("frontend/package.json", True),
        ("tests/browser/package-lock.json", True),
        ("frontend/.npmrc", True),
        ("backend/uv.lock", True),
        ("backend/requirements-dev.txt", True),
        ("frontend/vite.config.ts", True),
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
        # what an ordinary contribution changes
        ("README.md", False),
        ("docs/troubleshooting.md", False),
        ("docs/BRANCHING.md", False),
        ("frontend/src/features/ai/AppleRequirements.tsx", False),
        ("frontend/src/features/ai/AppleRequirements.test.tsx", False),
        ("frontend/src/main.tsx", False),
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
    assert "`approvers` names nobody" in refused({**good, "approvers": [], "paths": paths})
    assert "numeric account id" in refused({**good, "approvers": [{"login": "PazDak"}], "paths": paths})
    assert "numeric account id" in refused({**good, "approvers": [{"login": "PazDak", "id": True}], "paths": paths})
    assert "neither block nor warn" in refused({**good, "severity": "manual", "paths": paths})
    assert "`paths` lists no group" in refused(good)
    assert "lists nothing" in refused({**good, "paths": [{"group": "g"}]})
    assert "not a regular expression" in refused({**good, "paths": [{"group": "g", "patterns": ["("]}]})
    (tmp_path / "controls.yml").write_text("controls: [")
    with pytest.raises(review.Unreadable, match="could not be read"):
        review.load_control(tmp_path / "controls.yml")
    with pytest.raises(review.Unreadable, match="could not be read"):
        review.load_control(tmp_path / "absent.yml")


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
    assert "listed: .github/workflows/ci.yml (the checks and the repository's settings)" in out
    assert "listed: backend/uv.lock (dependencies and their lockfiles)" in out
    (said,) = [line for line in out.splitlines() if line.startswith("::error title=Outside review::PR-11: ")]
    assert "comes from a fork" in said and "not a finding against the change" in said
    assert "Files: .github/workflows/ci.yml (the checks and the repository's settings); backend/uv.lock" in said
    assert "Where it stands: PazDak has not approved this commit." in said
    assert f"({HEAD[:12]})" in said and "a later push needs a new approval" in said
    assert "`gh run rerun 4242`" in said and "CONTRIBUTING.md › Pull requests from a fork" in said
    assert "frontend/src/App.tsx" not in said


def test_the_owners_approval_of_this_commit_passes(github, capsys):
    github["files"] = [_file("backend/uv.lock")]
    github["reviews"] = [_review("COMMENTED"), _review("APPROVED"), _review("COMMENTED")]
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
        # the same login on another account, and the same account under another login: neither is the owner
        ([_review("APPROVED", user={"login": "PazDak", "id": 7})], "PazDak has not approved this commit"),
        ([_review("APPROVED", user={"login": "renamed", "id": 18309415})], "PazDak has not approved this commit"),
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


def test_a_file_moved_or_removed_from_a_listed_path_is_still_listed(github, capsys):
    github["files"] = [_file("docs/notes/egress.md", was="backend/app/core/egress.py"), _file("macos/scripts/notarize.sh")]
    assert review.run(_event()) == 1
    out = capsys.readouterr().out
    assert "listed: backend/app/core/egress.py (now docs/notes/egress.md) (the server's sign-in" in out
    assert "listed: macos/scripts/notarize.sh (the Mac app" in out


def test_a_long_list_is_named_in_part_and_counted(github, capsys):
    github["files"] = [_file(f"macos/scripts/s{n}.sh") for n in range(review.SHOWN + 5)]
    assert review.run(_event()) == 1
    out = capsys.readouterr().out
    assert "; and 5 more, all in this job's log." in out
    assert out.count("listed: ") == review.SHOWN + 5


# ---- what cannot be read does not pass --------------------------------------------------


@pytest.mark.parametrize("gone", ["files", "reviews"])
def test_a_read_github_refuses_fails_the_check(github, capsys, gone):
    github["files"], github["gone"] = [_file("README.md")], gone
    assert review.run(_event()) == 1
    said = capsys.readouterr().out
    assert "could not finish reading it, so it does not pass: GitHub's API refused the read (HTTP 502)." in said
    assert "Nothing was judged about the change itself." in said


def test_a_list_shorter_than_the_count_fails_the_check(github, capsys):
    github["files"], github["counted"] = [_file(f"docs/{n}.md") for n in range(3000)], 3400
    assert review.run(_event()) == 1
    assert "GitHub lists 3000 of this pull request's 3400 changed files and no more" in capsys.readouterr().out
    github["files"], github["counted"] = [_file("README.md")], 2
    assert review.run(_event()) == 1
    assert "GitHub counts 2 changed files and listed 1, so the list cannot be trusted yet" in capsys.readouterr().out


@pytest.mark.parametrize("heads", [[EARLIER, EARLIER], [HEAD, EARLIER]])
def test_a_pull_request_that_moved_while_it_was_read_fails_this_run(github, capsys, heads):
    github["files"], github["heads"] = [_file("README.md")], heads
    assert review.run(_event()) == 1
    said = capsys.readouterr().out
    assert f"this run read commit {HEAD[:12]}, and the pull request has moved to {EARLIER[:12]}" in said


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
    for body in ("{}", "not json", '{"pull_request": {"number": 1, "head": {"sha": 1}, "base": {"repo": {"full_name": "a/b"}}}}'):
        (tmp_path / "event.json").write_text(body)
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
        assert review.main([]) == 2
        assert "describes no pull request" in capsys.readouterr().out
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    assert review.main([]) == 2


def test_the_event_file_is_where_the_job_starts(monkeypatch, tmp_path, github, capsys):
    import json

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


def test_warn_in_the_register_annotates_and_passes(monkeypatch, github, capsys):
    monkeypatch.setattr(review, "load_control", lambda: {**CONTROL, "severity": "warn"})
    github["files"] = [_file("backend/uv.lock")]
    assert review.run(_event()) == 0
    assert "::warning title=Outside review::PR-11: " in capsys.readouterr().out


# ---- a file name is the contributor's, and is printed as one line of plain characters ------


@pytest.mark.parametrize(
    "name",
    [
        "macos/x\n::error::forged",
        "macos/x\r\n::add-mask::y",
        "macos/%0A::warning::z",
        "macos/::stop-commands::t",
        "macos/\u2028::notice::u",
        'macos/"quoted" `tick`',
        # the older command form, which the runner takes from anywhere in a line
        "macos/##[error]forged",
        "macos/x ##[add-mask]y",
        "macos/###[stop-commands]t",
        "macos/#%23[warning]z",
    ],
)
def test_a_file_name_cannot_start_a_line_or_a_workflow_command(github, capsys, name):
    github["files"] = [_file(name)]
    assert review.run(_event()) == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line.split("::")[1].split(" ")[0] for line in lines if line.startswith("::")] == ["error"]
    assert len(lines) == 3  # what was read, the one listed file, the one annotation
    shown = review._show(name)
    assert shown.isascii() and shown.isprintable() and "::" not in shown and "%0A" not in shown
    assert "##" not in shown and not any("##" in line for line in lines)
    assert all(line.count("::") == 2 for line in lines if line.startswith("::"))

#!/usr/bin/env python3
"""The outside review check (PR-11, docs/BRANCHING.md §7): a review aid for pull requests that arrive from a fork.

The `Outside review` job runs it once for every pull request into `main`. A pull request whose head branch is in this
repository passes at once and reads nothing else. One from a fork is read through GitHub's API: the files it changes are held
against the path list in `docs/controls.yml`, and when it changes a listed file the check fails, names the files, and stays
failed until an account in the register's `approvers` has approved the head commit. The approval belongs to the commit it was
given on, so a later push needs its own.

    Usage:  GITHUB_EVENT_PATH=… GH_TOKEN=… .github/scripts/check_outside_review.py
            .github/scripts/check_outside_review.py --self-test

It is a list of where to look, not a judgement of the change: most outside pull requests touch none of it and never see more
than a pass. It reads the pull request and never runs it. The job starts on `pull_request_target`, so the workflow, this
script and the register are `main`'s copies and nothing the pull request carries is checked out. A file name is the one thing
it prints that a contributor wrote, and `_show` is how every name is printed.

Two things follow from running `main`'s copy. A pull request cannot change the list it is held to; a change to the list
takes effect when it merges. And no pull request can repair this check for itself, so a pull request from this repository
passes before the register is opened: a register this script cannot read holds back outside pull requests only, never the
change that would mend it. What cannot be read fails, and the message says what could not be read.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs" / "controls.yml"
CHECK = "outside-review"
OK, FAIL = "ok", "fail"
DECISIVE = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}  # a comment review neither gives an approval nor takes one back
SHOWN = 12  # the files the annotation names; the job log names every one
PER_PAGE = 100
WHERE = "CONTRIBUTING.md › Pull requests from a fork"


class Unreadable(Exception):
    """Something the verdict needs could not be read. An outside pull request then fails; it is never passed unread."""


class Superseded(Exception):
    """The pull request moved on while this run was reading it. The newer commit has a run of its own."""


# ---- the register ----------------------------------------------------------------------


def load_control(path: Path = MANIFEST) -> dict:
    """The register's one `check: outside-review` entry, held to the shape this script reads."""
    try:
        import yaml  # here, not at the top: a pull request from this repository passes without it
    except ImportError as exc:
        raise Unreadable("PyYAML is not installed on this runner, so docs/controls.yml cannot be read") from exc
    try:
        manifest = yaml.safe_load(path.read_text())
        found = [c for c in manifest["controls"] if isinstance(c, dict) and c.get("check") == CHECK]
    except (OSError, yaml.YAMLError, TypeError, KeyError) as exc:
        raise Unreadable(f"docs/controls.yml could not be read ({exc.__class__.__name__})") from exc
    if len(found) != 1:
        raise Unreadable(f"docs/controls.yml holds {len(found)} `check: {CHECK}` entries; this check reads exactly one")
    control = found[0]
    wrong = _shape_problems(control)
    if wrong:
        raise Unreadable(
            f"the {control.get('id', CHECK)} entry in docs/controls.yml is not in the shape this check reads: {wrong[0]}"
        )
    return control


def _shape_problems(control: dict) -> list[str]:
    wrong = []
    if control.get("severity") not in {"block", "warn"}:
        wrong.append("`severity` is neither block nor warn")
    approvers = control.get("approvers")
    if not isinstance(approvers, list) or not approvers:
        wrong.append("`approvers` names nobody")
    elif not all(isinstance(a, dict) and isinstance(a.get("login"), str) and type(a.get("id")) is int for a in approvers):
        wrong.append("an `approvers` line lacks a login or a numeric account id")
    groups = control.get("paths")
    if not isinstance(groups, list) or not groups:
        return [*wrong, "`paths` lists no group"]
    for group in groups:
        name = group.get("group") if isinstance(group, dict) else None
        if not isinstance(name, str) or not name:
            wrong.append("a `paths` entry has no `group` name")
            continue
        lines = [(kind, group.get(kind, [])) for kind in ("patterns", "files", "absent")]
        if not all(isinstance(held, list) and all(isinstance(line, str) and line for line in held) for _, held in lines):
            wrong.append(f"group `{name}` has a line that is not text")
            continue
        if not any(held for _, held in lines):
            wrong.append(f"group `{name}` lists nothing")
        for kind, held in lines:
            for line in held if kind != "files" else []:
                try:
                    re.compile(line)
                except re.error as exc:
                    wrong.append(f"group `{name}`: `{line}` is not a regular expression ({exc})")
    return wrong


def group_of(control: dict, path: str) -> str | None:
    """The first group that lists this path, or None."""
    for group in control["paths"]:
        if path in group.get("files", []):
            return group["group"]
        if any(re.search(line, path) for line in [*group.get("patterns", []), *group.get("absent", [])]):
            return group["group"]
    return None


def register_problems(control: dict, tracked: list[str]) -> list[str]:
    """The list held to the tree: a line that lists no file is one a rename left behind, and says nothing when it should."""
    wrong = []
    for group in control["paths"]:
        name = group["group"]
        for line in group.get("patterns", []):
            if not any(re.search(line, path) for path in tracked):
                wrong.append(f"group `{name}`: pattern `{line}` matches no tracked file")
        for line in group.get("files", []):
            if line not in tracked:
                wrong.append(f"group `{name}`: `{line}` is not a tracked file")
        for line in group.get("absent", []):
            here = [path for path in tracked if re.search(line, path)]
            if here:
                wrong.append(f"group `{name}`: `{line}` is under `absent` and {here[0]} is tracked; move the line to `patterns`")
    return wrong


# ---- the verdict -----------------------------------------------------------------------


def is_outside(pull: dict) -> bool:
    """A head branch anywhere but the base repository. A fork that has since been deleted has no repository to name."""
    head = (pull.get("head") or {}).get("repo") or {}
    return head.get("full_name") != pull["base"]["repo"]["full_name"]


def listed_files(control: dict, files: list[dict]) -> list[tuple[str, str]]:
    """(what to show, group) for each changed file on the list. A file moved off a listed path counts by its old name."""
    hits = []
    for entry in files:
        new, old = entry.get("filename") or "", entry.get("previous_filename") or ""
        for name in dict.fromkeys(n for n in (new, old) if n):
            group = group_of(control, name)
            if group:
                shown = _show(new) if name == new else f"{_show(old)} (now {_show(new)})"
                hits.append((shown, group))
                break
    return hits


def standing(reviews: list[dict], approvers: list[dict], head: str) -> tuple[bool, str]:
    """Whether an approver's latest verdict is an approval of this commit, and the sentence that says where it stands."""
    notes = []
    for approver in approvers:
        own = [
            r
            for r in reviews
            if (r.get("user") or {}).get("id") == approver["id"]
            and str((r.get("user") or {}).get("login", "")).casefold() == approver["login"].casefold()
            and r.get("state") in DECISIVE
        ]
        if not own:
            continue
        last, commit = own[-1], str(own[-1].get("commit_id") or "")
        if last["state"] == "APPROVED" and commit == head:
            return True, f"{approver['login']} approved this commit"
        if last["state"] == "APPROVED":
            earlier = f"an earlier commit ({commit[:12]})" if commit else "an earlier commit"
            notes.append(f"{approver['login']} approved {earlier}, and this commit needs its own approval")
        elif last["state"] == "CHANGES_REQUESTED":
            notes.append(f"{approver['login']} asked for changes")
        else:
            notes.append(f"{approver['login']}'s approval was dismissed")
    names = " or ".join(a["login"] for a in approvers)
    return False, "; ".join(notes) if notes else f"{names} has not approved this commit"


def judge(files: list[dict], reviews: list[dict], control: dict, head: str) -> tuple[str, str, list[tuple[str, str]]]:
    """(verdict, the sentence for it, the listed files) for an outside pull request whose files and reviews were read."""
    hits = listed_files(control, files)
    if not hits:
        return OK, f"a pull request from a fork that changes none of the listed paths ({len(files)} files read)", hits
    approved, where = standing(reviews, control["approvers"], head)
    return (OK if approved else FAIL), where, hits


# ---- what GitHub is asked --------------------------------------------------------------


def _api(path: str, jq: str) -> list:
    """One GET through `gh`, every page, as the objects `jq` emits one to a line."""
    try:
        done = subprocess.run(
            ["gh", "api", "--paginate", path, "--jq", jq], check=True, capture_output=True, text=True, timeout=120, cwd=ROOT
        )
        return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
    except FileNotFoundError as exc:
        raise Unreadable("the `gh` command is not on this runner, so GitHub could not be asked") from exc
    except subprocess.TimeoutExpired as exc:
        raise Unreadable("GitHub's API did not answer within two minutes") from exc
    except subprocess.CalledProcessError as exc:
        said = (exc.stderr or "").strip().splitlines()
        raise Unreadable(f"GitHub's API refused the read ({_show(said[-1]) if said else 'no reason given'})") from exc
    except json.JSONDecodeError as exc:
        raise Unreadable("GitHub's API answered with something that is not JSON") from exc


def read_pull(repo: str, number: int) -> dict:
    rows = _api(f"repos/{repo}/pulls/{number}", "{head: .head.sha, changed_files}")
    if len(rows) != 1 or not isinstance(rows[0].get("changed_files"), int):
        raise Unreadable("GitHub's API did not describe the pull request")
    return rows[0]


def read_files(repo: str, number: int) -> list[dict]:
    return _api(f"repos/{repo}/pulls/{number}/files?per_page={PER_PAGE}", ".[] | {filename, previous_filename}")


def read_reviews(repo: str, number: int) -> list[dict]:
    jq = ".[] | {state, commit_id, user: {login: .user.login, id: .user.id}}"
    return _api(f"repos/{repo}/pulls/{number}/reviews?per_page={PER_PAGE}", jq)


# ---- what it prints --------------------------------------------------------------------


def _show(name: str) -> str:
    """A contributor-written name as one line of plain characters that the runner reads as text and nothing more.

    The runner takes a workflow command from a line that starts with `::`, and the older `##[name]` form from anywhere in a
    line. So a name printed here keeps no line break or control character, no `%` the runner would decode into one, and
    neither `::` nor `##`.
    """
    plain = json.dumps(str(name), ensure_ascii=True)[1:-1]
    return plain.replace("%", "%25").replace("::", ":\\u003a").replace("##", "#\\u0023")


def _annotate(level: str, text: str) -> None:
    print(f"::{level} title=Outside review::{text}")


def _refusal(control: dict, where: str, hits: list[tuple[str, str]], head: str) -> str:
    named = "; ".join(f"{shown} ({group})" for shown, group in hits[:SHOWN])
    more = f"; and {len(hits) - SHOWN} more, all in this job's log" if len(hits) > SHOWN else ""
    names = " or ".join(a["login"] for a in control["approvers"])
    run = os.environ.get("GITHUB_RUN_ID", "")
    again = f"choose Re-run on this check, or `gh run rerun {run}`" if run.isdigit() else "choose Re-run on this check"
    return (
        f"{control['id']}: this pull request comes from a fork and changes files the maintainer reads line by line before "
        f"merging. That is a list of where to look, not a finding against the change, and there is nothing for its author "
        f"to do. Files: {named}{more}. Where it stands: {where}. The check passes once {names} has approved this commit "
        f"({head[:12]}) and the check has run again; a later push needs a new approval. Maintainer: read those files, "
        f"approve the commit in the pull request's review box, then {again}. {WHERE} says why these files."
    )


# ---- running ---------------------------------------------------------------------------


def run(event: dict) -> int:
    pull = event["pull_request"]
    repo = pull["base"]["repo"]["full_name"]
    if not is_outside(pull):
        print(f"ok: the head branch is in {repo}; this check reads only pull requests that come from a fork")
        return 0
    head, cid, blocks = str(pull["head"]["sha"]), CHECK, True
    try:
        control = load_control()
        cid, blocks = control["id"], control["severity"] == "block"
        number = int(pull["number"])
        if not re.fullmatch(r"[0-9a-f]{40}", head):
            raise Unreadable("the event names no head commit")
        before = read_pull(repo, number)
        files, reviews = read_files(repo, number), read_reviews(repo, number)
        after = read_pull(repo, number)
        for seen in (before, after):
            if seen["head"] != head:
                raise Superseded(str(seen["head"]))
        counted = after["changed_files"]
        if len(files) != counted and counted > len(files) >= 3000:
            raise Unreadable(
                f"GitHub lists {len(files)} of this pull request's {counted} changed files and no more (its API stops at "
                "3,000), and a file this check cannot see is a file nobody was told to read. Split the pull request"
            )
        if len(files) != counted:
            raise Unreadable(f"GitHub counts {counted} changed files and listed {len(files)}, so the list cannot be trusted yet")
        verdict, where, hits = judge(files, reviews, control, head)
    except Superseded as moved:
        _annotate(
            "error" if blocks else "warning",
            f"{cid}: this run read commit {head[:12]}, and the pull request has moved to {str(moved)[:12]}, which has its own "
            "run of this check. There is nothing to do with this one.",
        )
        return 1 if blocks else 0
    except Unreadable as exc:
        _annotate(
            "error" if blocks else "warning",
            f"{cid}: this pull request comes from a fork, and the check could not finish reading it, so it does not pass: "
            f"{exc}. Nothing was judged about the change itself. Run the check again; if it says the same, what it names is "
            "where to look.",
        )
        return 1 if blocks else 0
    except Exception as exc:  # the error's kind and no more: its text could carry a name the contributor wrote
        _annotate(
            "error",
            f"{cid}: this pull request comes from a fork, and the check stopped on an error it does not know "
            f"({exc.__class__.__name__}), so it does not pass. Nothing was judged about the change itself. That is a fault "
            "in the check, not in the pull request: report it with a link to this run.",
        )
        return 1
    print(f"read: {len(files)} changed files, {len(reviews)} reviews, at commit {head[:12]}")
    for shown, group in hits:
        print(f"listed: {shown} ({group})")
    if verdict == OK:
        print(f"{cid}: ok: {where}")
        return 0
    _annotate("error" if blocks else "warning", _refusal(control, where, hits, head))
    return 1 if blocks else 0


def self_test() -> int:
    """The register against the tree, from a checkout. The pull request's own test job runs the same through pytest."""
    try:
        control = load_control()
        listing = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True, text=True, cwd=ROOT).stdout
    except (Unreadable, OSError, subprocess.CalledProcessError) as exc:
        print(f"self-test: {exc}")
        return 1
    tracked = [path for path in listing.split("\0") if path]
    wrong = register_problems(control, tracked)
    for line in wrong:
        print(f"self-test: {line}")
    if not wrong:
        print(
            f"self-test: {control['id']} lists {sum(1 for p in tracked if group_of(control, p))} of {len(tracked)} tracked files"
        )
    return 1 if wrong else 0


def _event(path: str | None) -> dict:
    """The event GitHub wrote for this job, held to the four things `run` reads before it knows where the head lives."""
    with open(path or "") as handle:
        event = json.load(handle)
    pull = event["pull_request"]
    if not all(isinstance(text, str) for text in (pull["base"]["repo"]["full_name"], pull["head"]["sha"])):
        raise TypeError("the base repository or the head commit is not text")
    int(pull["number"])
    return event


def main(argv: list[str]) -> int:
    if "--self-test" in argv:
        return self_test()
    try:
        event = _event(os.environ.get("GITHUB_EVENT_PATH"))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        _annotate("error", f"{CHECK}: the event that started this job describes no pull request ({exc.__class__.__name__})")
        return 2
    return run(event)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

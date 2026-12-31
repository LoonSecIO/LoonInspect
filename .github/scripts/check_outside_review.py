#!/usr/bin/env python3
"""The outside review check (PR-11, docs/BRANCHING.md §7): a review aid for pull requests that arrive from a fork.

The `Outside review` job runs it once for every pull request into `main`. A pull request whose head branch is in this
repository passes at once and reads nothing else. One from a fork is read through GitHub's API: the files it changes are held
against the path list in `docs/controls.yml`, and when it changes a listed file the check fails, names the files, and stays
failed until an account in the register's `approvers` has approved the head commit and the check has run again. The approval
belongs to the commit it was given on, so a later push needs its own.

    Usage:  GITHUB_EVENT_PATH=… GH_TOKEN=… .github/scripts/check_outside_review.py
            .github/scripts/check_outside_review.py --self-test
            .github/scripts/check_outside_review.py --policy > .github/outside-review-policy.json

It is a list of where to look, not a judgement of the change, and a pull request that changes none of it never sees more
than a pass. It reads the pull request and never runs it. The job starts on `pull_request_target`, so the workflow, this
script and the register are `main`'s copies and nothing the pull request carries is checked out. A file name is the one thing
it prints that a contributor wrote, and `_show` is how every name is printed.

Two things follow from running `main`'s copy. A pull request cannot change the list it is held to; a change to the list
takes effect when it merges. And no pull request can repair this check for itself, so a pull request from this repository
passes before the register is opened: a register this script cannot read holds back outside pull requests only, never the
change that would mend it. What cannot be read fails, and the message says what could not be read.

The result is of the moment the check ran. GitHub starts no job of this kind when a review is given, changed or dismissed,
so the check runs again by hand: after the approval, and again if the approval is withdrawn. Both messages say so.

`.github/outside-review-policy.json` is the register entry written out as JSON, for a tool that reads JSON and not YAML.
`--policy` writes it and nothing else does. This check never reads it to judge a pull request: the register decides every
verdict. `--self-test` and the test suite are what hold the two in step.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs" / "controls.yml"
POLICY = ROOT / ".github" / "outside-review-policy.json"
POLICY_SCHEMA = 1  # the shape of that file; a reader that does not know the number it finds does not read on
REWRITE = ".github/scripts/check_outside_review.py --policy > .github/outside-review-policy.json"
CHECK = "outside-review"
OK, FAIL, STUCK = "ok", "fail", "stuck"
STATES = {"APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING"}  # every state GitHub gives a review
DECISIVE = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}  # a comment review neither gives an approval nor takes one back
CHANGES = {"added", "removed", "modified", "renamed", "copied", "changed", "unchanged"}  # every way GitHub says a file changed
MOVED = {"renamed", "copied"}  # the two that come with the name the file had
COMMIT = re.compile(r"[0-9a-f]{40}")
SHOWN = 12  # the files the annotation names; the job log names every one
PER_PAGE = 100
WHERE = "CONTRIBUTING.md › Pull requests from a fork"


class Unreadable(Exception):
    """Something the verdict needs could not be read. An outside pull request then fails; it is never passed unread."""


class Superseded(Exception):
    """The pull request is no longer the one this run was started for, and the message says what moved."""


# ---- the register ----------------------------------------------------------------------


def read_control(path: Path = MANIFEST) -> dict:
    """The list an outside pull request is held to: the register's one `check: outside-review` entry, in the shape read here."""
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
    if not isinstance(control.get("id"), str) or not control["id"]:
        wrong.append("it has no `id`")
    if control.get("severity") != "block":
        wrong.append("`severity` is not block, and this check has no other mode")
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


def policy(control: dict) -> dict:
    """The register entry as its JSON copy holds it.

    Every group in the register's order, each with all three kinds of line (an empty list where the register has none),
    and the approvers. A path is read against the groups in that order and the first that lists it names it; an expression
    is a `patterns` or an `absent` line, read with Python's `re.search` over the path. `digest` is the SHA-256 of every
    other field in the form `_canonical` writes, so a reader holding only this file can tell a cut or hand-altered copy
    from a whole one: it checks `schema`, `control` and `source` for the values it expects, counts again, and hashes
    again. It is not a signature. Whoever can write the file can write its digest.
    """
    paths = [
        {
            "group": g["group"],
            "patterns": list(g.get("patterns", [])),
            "files": list(g.get("files", [])),
            "absent": list(g.get("absent", [])),
        }
        for g in control["paths"]
    ]
    held = {
        "schema": POLICY_SCHEMA,
        "control": control["id"],
        "source": "docs/controls.yml",
        "counts": {
            "groups": len(paths),
            "expressions": sum(len(g["patterns"]) + len(g["absent"]) for g in paths),
            "files": sum(len(g["files"]) for g in paths),
        },
        "approvers": [{"login": a["login"], "id": a["id"]} for a in control["approvers"]],
        "paths": paths,
    }
    return {**held, "digest": hashlib.sha256(_canonical(held)).hexdigest()}


def _canonical(held: dict) -> bytes:
    """One spelling of the copy without its digest, for the digest: keys sorted, no spaces, ASCII."""
    return json.dumps(held, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def policy_text(control: dict) -> str:
    """The exact text of `.github/outside-review-policy.json` for this register entry."""
    return json.dumps(policy(control), indent=2, ensure_ascii=True) + "\n"


def policy_problem(control: dict, path: Path | None = None) -> str | None:
    """Why the JSON copy cannot stand for the register entry, or None when it is that entry word for word."""
    try:
        text = (path or POLICY).read_text()
    except (OSError, UnicodeDecodeError):
        return f"the JSON copy of the list, .github/outside-review-policy.json, is missing; `{REWRITE}` writes it"
    if text != policy_text(control):
        return (
            "the JSON copy of the list, .github/outside-review-policy.json, does not match docs/controls.yml; "
            f"`{REWRITE}` writes it again"
        )
    return None


def group_of(control: dict, path: str) -> str | None:
    """The first group that lists this path, or None. The register's order is the order they are asked in."""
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
            if here:  # a tracked name is whatever its committer typed, so it is shown the way a changed file's name is
                wrong.append(
                    f"group `{name}`: `{line}` is under `absent` and {_show(here[0])} is tracked; move the line to `patterns`"
                )
    return wrong


# ---- what GitHub answered, held to what the verdict reads ---------------------------------


def checked_files(rows: list) -> list[dict]:
    """GitHub's rows for the changed files. A row this check cannot read is a file nobody was told to read, so it fails."""
    seen = set()
    for row in rows:
        name = row.get("filename") if isinstance(row, dict) else None
        if not isinstance(name, str) or not name:
            raise Unreadable("GitHub listed a changed file without its name")
        if name in seen:
            raise Unreadable("GitHub listed one changed file twice, so its list does not match its count file for file")
        seen.add(name)
        status, was = row.get("status"), row.get("previous_filename")
        if status is None or status == "":
            raise Unreadable("GitHub listed a changed file without saying how it changed")
        if not isinstance(status, str) or status not in CHANGES:  # a kind not known here could be a move read as an edit
            raise Unreadable("GitHub listed a changed file with a kind of change this check does not know")
        if was is not None and (not isinstance(was, str) or not was):
            raise Unreadable("GitHub listed a changed file whose earlier name is not text")
        if status in MOVED and not was:
            raise Unreadable(f"GitHub listed a {status} file without the name it had")
    return rows


def checked_reviews(rows: list, approvers: list[dict]) -> list[dict]:
    """GitHub's rows for the reviews. One this check cannot read fails, so it never leaves an older approval standing."""
    for row in rows:
        state = row.get("state") if isinstance(row, dict) else None
        if not isinstance(state, str) or state not in STATES:
            raise Unreadable("GitHub listed a review in a state this check does not know")
        user = row.get("user")
        if user is None and state in DECISIVE:
            raise Unreadable(
                "GitHub listed a review that gives or takes back an approval with no account behind it, so this check "
                "cannot say whether it took back an approval this pull request was given. That review stays on the pull "
                "request, so the check will say this each time; the same commits opened as a new pull request are read "
                "without it"
            )
        if user is None:
            continue  # a comment by an account that no longer exists, which changes no approval
        if not isinstance(user, dict) or type(user.get("id")) is not int or not isinstance(user.get("login"), str):
            raise Unreadable("GitHub listed a review without saying whose it is")
        for approver in approvers:
            if (user["id"] == approver["id"]) != (user["login"].casefold() == approver["login"].casefold()):
                raise Unreadable(
                    f"a review is by an account that matches {approver['login']} in the register by login or by account id "
                    "but not by both, so this check cannot say whose it is"
                )
    return rows


# ---- the verdict -----------------------------------------------------------------------


def is_outside(pull: dict) -> bool:
    """A head branch anywhere but the base repository. A fork that has since been deleted has no repository to name."""
    head = (pull.get("head") or {}).get("repo") or {}
    return head.get("full_name") != pull["base"]["repo"]["full_name"]


def listed_files(control: dict, files: list[dict]) -> list[str]:
    """One line for each changed file on the list, naming its group.

    A moved or copied file is read under both names: the path it came from is listed first with its group, then where it
    went, so a file taken off a listed path shows even when it lands on another one.
    """
    lines = []
    for entry in files:
        new, old = entry["filename"], entry.get("previous_filename") or ""
        here, was = group_of(control, new), group_of(control, old) if old else None
        if was:
            went = "copied to" if entry.get("status") == "copied" else "now"
            lines.append(f"{_show(old)} ({was}), {went} {_show(new)}" + (f" ({here})" if here else ""))
        elif here:
            lines.append(f"{_show(new)} ({here})")
    return lines


def standing(reviews: list[dict], approvers: list[dict], head: str) -> tuple[bool, str]:
    """Whether an approver's latest verdict is an approval of this commit, and the sentence that says where it stands."""
    notes = []
    for approver in approvers:
        own = [r for r in reviews if (r.get("user") or {}).get("id") == approver["id"] and r["state"] in DECISIVE]
        if not own:
            continue
        last, commit = own[-1], own[-1].get("commit_id")
        if last["state"] == "APPROVED" and not (isinstance(commit, str) and COMMIT.fullmatch(commit)):
            notes.append(
                f"GitHub does not say which commit {approver['login']}'s approval was given on, so it stands for none, "
                "and this commit needs its own approval"
            )
        elif last["state"] == "APPROVED" and commit == head:
            return True, f"{approver['login']} approved this commit"
        elif last["state"] == "APPROVED":
            notes.append(f"{approver['login']} approved another commit ({commit[:12]}), and this commit needs its own approval")
        elif last["state"] == "CHANGES_REQUESTED":
            notes.append(f"{approver['login']} asked for changes")
        else:
            notes.append(f"{approver['login']}'s approval was dismissed")
    names = " or ".join(a["login"] for a in approvers)
    return False, "; ".join(notes) if notes else f"{names} has not approved this commit"


def judge(files: list[dict], reviews: list[dict], control: dict, head: str, author: int | None) -> tuple[str, str, list[str]]:
    """(verdict, the sentence for it, the listed files) for an outside pull request whose files and reviews were read.

    `author` is the account id of whoever opened the pull request. GitHub lets nobody approve their own pull request, so
    one opened from a fork by the only account in `approvers` can never be approved; that is STUCK, and says so.
    """
    hits = listed_files(control, files)
    if not hits:
        return OK, f"a pull request from a fork that changes none of the listed paths ({len(files)} files read)", hits
    approvers = control["approvers"]
    if all(approver["id"] == author for approver in approvers):
        names = " or ".join(a["login"] for a in approvers)
        return STUCK, f"its author, {names}, is the only account whose approval this check takes", hits
    approved, where = standing(reviews, approvers, head)
    return (OK if approved else FAIL), where, hits


# ---- what GitHub is asked --------------------------------------------------------------


def _api(path: str) -> list:
    """One GET through `gh`, every page, as the JSON documents GitHub sent, in order."""
    try:
        done = subprocess.run(
            ["gh", "api", "--paginate", path], check=True, capture_output=True, encoding="utf-8", timeout=120, cwd=ROOT
        )
        return _documents(done.stdout)
    except FileNotFoundError as exc:
        raise Unreadable("the `gh` command is not on this runner, so GitHub could not be asked") from exc
    except subprocess.TimeoutExpired as exc:
        raise Unreadable("GitHub's API did not answer within two minutes") from exc
    except subprocess.CalledProcessError as exc:
        said = (exc.stderr or "").strip().splitlines()
        raise Unreadable(f"GitHub's API refused the read ({_show(said[-1]) if said else 'no reason given'})") from exc
    except ValueError as exc:  # text that is not UTF-8, or not JSON
        raise Unreadable("GitHub's API answered with something that is not JSON") from exc


def _documents(text: str) -> list:
    """The JSON documents in `gh`'s output. It writes the pages of a listing as one list or as one list after another."""
    decoder, between, found, at = json.JSONDecoder(), re.compile(r"[ \t\r\n]*"), [], 0
    while True:
        at = between.match(text, at).end()
        if at == len(text):
            return found
        document, at = decoder.raw_decode(text, at)
        found.append(document)


def _rows(path: str) -> list:
    """Every row of a listing, as GitHub wrote it: nothing is picked out of a row before the verdict's own reading of it."""
    rows = []
    for page in _api(path):
        if not isinstance(page, list):
            raise Unreadable("GitHub's API answered a listing with something that is not a list")
        rows.extend(page)
    return rows


def read_pull(repo: str, number: int) -> dict:
    """The pull request as it stands now: its head commit, the branch and commit it is held against, and its file count."""
    documents = _api(f"repos/{repo}/pulls/{number}")
    one = documents[0] if len(documents) == 1 and isinstance(documents[0], dict) else {}
    head, base = (one.get(side) if isinstance(one.get(side), dict) else {} for side in ("head", "base"))
    seen = {
        "head": head.get("sha"),
        "base": base.get("ref"),
        "base_sha": base.get("sha"),
        "changed_files": one.get("changed_files"),
    }
    if not all(isinstance(seen[key], str) and COMMIT.fullmatch(seen[key]) for key in ("head", "base_sha")):
        raise Unreadable("GitHub's API did not name the pull request's head commit and the commit it is held against")
    if not isinstance(seen["base"], str) or not seen["base"]:
        raise Unreadable("GitHub's API did not name the branch the pull request points at")
    if type(seen["changed_files"]) is not int:
        raise Unreadable("GitHub's API did not count the pull request's files")
    return seen


def read_files(repo: str, number: int) -> list:
    return _rows(f"repos/{repo}/pulls/{number}/files?per_page={PER_PAGE}")


def read_reviews(repo: str, number: int) -> list:
    return _rows(f"repos/{repo}/pulls/{number}/reviews?per_page={PER_PAGE}")


# ---- what it prints --------------------------------------------------------------------


def _show(name: str) -> str:
    """A contributor-written name as one line of plain characters that the runner reads as text and nothing more.

    The runner takes a workflow command from a line that starts with `::`, and the older `##[name]` form from anywhere in a
    line. So a name printed here keeps no line break or control character, no `%` the runner would decode into one, and
    neither `::` nor `##`.
    """
    plain = json.dumps(str(name), ensure_ascii=True)[1:-1]
    return plain.replace("%", "%25").replace("::", ":\\u003a").replace("##", "#\\u0023")


def _annotate(text: str, kind: str = "error") -> None:
    print(f"::{kind} title=Outside review::{text}")


def _refusal(control: dict, verdict: str, where: str, hits: list[str], head: str) -> str:
    named = "; ".join(hits[:SHOWN])
    more = f"; and {len(hits) - SHOWN} more, all in this job's log" if len(hits) > SHOWN else ""
    opening = (
        f"{control['id']}: this pull request comes from a fork and changes files the maintainer reads line by line before "
        f"merging. That is a list of where to look, not a finding against the change. Files: {named}{more}. "
    )
    if verdict == STUCK:
        return opening + (
            f"It cannot pass from a fork: {where}, and GitHub lets nobody approve their own pull request. Open it from a "
            f"branch in this repository instead; this check reads only pull requests that come from a fork. {WHERE} says "
            "why these files."
        )
    names = " or ".join(a["login"] for a in control["approvers"])
    run = os.environ.get("GITHUB_RUN_ID", "")
    again = f"choose Re-run on this check, or `gh run rerun {run}`" if run.isdigit() else "choose Re-run on this check"
    return opening + (
        f"There is nothing for its author to do. Where it stands: {where}. The check passes once {names} has approved this "
        f"commit ({head[:12]}) and the check has run again; a later push needs a new approval. Maintainer: read those "
        f"files, approve the commit in the pull request's review box, then {again}. {WHERE} says why these files."
    )


# ---- running ---------------------------------------------------------------------------


def run(event: dict) -> int:
    pull = event["pull_request"]
    repo = pull["base"]["repo"]["full_name"]
    if not is_outside(pull):
        print(f"ok: the head branch is in {repo}; this check reads only pull requests that come from a fork")
        return 0
    head, base, held, cid = str(pull["head"]["sha"]), str(pull["base"]["ref"]), str(pull["base"]["sha"]), CHECK
    try:
        control = read_control()
        cid = control["id"]
        number = int(pull["number"])
        if not COMMIT.fullmatch(head):
            raise Unreadable("the event names no head commit")
        if not COMMIT.fullmatch(held):
            raise Unreadable("the event does not name the commit the pull request is held against")
        before = read_pull(repo, number)
        files, reviews = read_files(repo, number), read_reviews(repo, number)
        after = read_pull(repo, number)
        for seen in (before, after):
            if seen["head"] != head:
                raise Superseded(
                    f"this run read commit {head[:12]}, and the pull request has moved to {seen['head'][:12]}, which has its "
                    "own run of this check"
                )
            if seen["base"] != base:
                raise Superseded(
                    f"this run was started for a pull request into `{_show(base)}`, and the pull request now points at "
                    "another branch. Pointing it back starts a run of its own"
                )
            if seen["base_sha"] != held:
                raise Superseded(
                    f"this run was started with the pull request held against commit {held[:12]} of `{_show(base)}`, and it "
                    f"is now held against {seen['base_sha'][:12]}. The change that moved it started a run of its own"
                )
        if before != after:
            raise Unreadable(
                "the pull request's count of files changed while it was being read, so what was read is of two different moments"
            )
        counted = after["changed_files"]
        if len(files) != counted and counted > len(files) >= 3000:
            raise Unreadable(
                f"GitHub lists {len(files)} of this pull request's {counted} changed files and no more (its API stops at "
                "3,000), and a file this check cannot see is a file nobody was told to read. Split the pull request"
            )
        if len(files) != counted:
            raise Unreadable(f"GitHub counts {counted} changed files and listed {len(files)}, so the list cannot be trusted yet")
        author = (pull.get("user") or {}).get("id")
        verdict, where, hits = judge(
            checked_files(files),
            checked_reviews(reviews, control["approvers"]),
            control,
            head,
            author if type(author) is int else None,
        )
    except Superseded as moved:
        _annotate(f"{cid}: {moved}. There is nothing to do with this one.")
        return 1
    except Unreadable as exc:
        _annotate(
            f"{cid}: this pull request comes from a fork, and the check could not finish reading it, so it does not pass: "
            f"{exc}. Nothing was judged about the change itself. Run the check again; if it says the same, what it names is "
            "where to look."
        )
        return 1
    except Exception as exc:  # the error's kind and no more: its text could carry a name the contributor wrote
        _annotate(
            f"{cid}: this pull request comes from a fork, and the check stopped on an error it does not know "
            f"({exc.__class__.__name__}), so it does not pass. Nothing was judged about the change itself. That is a fault "
            "in the check, not in the pull request: report it with a link to this run."
        )
        return 1
    print(f"read: {len(files)} changed files, {len(reviews)} reviews, at commit {head[:12]}")
    for line in hits:
        print(f"listed: {line}")
    if verdict == OK:
        print(f"{cid}: ok: {where}")
        if hits:  # passed on an approval, which this result does not follow if it is later withdrawn
            _annotate(
                f"{cid}: {where} ({head[:12]}), so this run passes. The result is of the moment it ran: no review starts "
                "this check, so if that approval is withdrawn, run the check again and it fails.",
                kind="notice",
            )
        return 0
    _annotate(_refusal(control, verdict, where, hits, head))
    return 1


def tracked_files() -> list[str]:
    """Every tracked path. Git keeps a name as bytes and not every name is UTF-8, so each is decoded as the system would."""
    listing = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True, cwd=ROOT).stdout
    return [os.fsdecode(path) for path in listing.split(b"\0") if path]


def self_test() -> int:
    """The register against the tree and against its JSON copy, from a checkout. The pull request's tests run the same."""
    try:
        control = read_control()
        tracked = tracked_files()
    except Unreadable as exc:
        print(f"self-test: {exc}")
        return 1
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"self-test: the tracked files could not be listed with git ({exc.__class__.__name__})")
        return 1
    wrong = register_problems(control, tracked)
    differs = policy_problem(control)
    if differs:
        wrong.append(differs)
    for line in wrong:
        print(f"self-test: {line}")
    if not wrong:
        print(
            f"self-test: {control['id']} lists {sum(1 for p in tracked if group_of(control, p))} of {len(tracked)} tracked files"
        )
    return 1 if wrong else 0


def _event(path: str | None) -> dict:
    """The event GitHub wrote for this job, held to what `run` reads before it knows where the head branch lives."""
    with open(path or "") as handle:
        event = json.load(handle)
    pull = event["pull_request"]
    base = pull["base"]
    if not all(isinstance(text, str) for text in (base["repo"]["full_name"], base["ref"], base["sha"], pull["head"]["sha"])):
        raise TypeError("the base repository, the base branch, the base commit or the head commit is not text")
    int(pull["number"])
    return event


def main(argv: list[str]) -> int:
    if "--self-test" in argv:
        return self_test()
    if "--policy" in argv:
        try:
            sys.stdout.write(policy_text(read_control()))
        except Unreadable as exc:
            print(f"--policy: {exc}", file=sys.stderr)
            return 1
        return 0
    try:
        event = _event(os.environ.get("GITHUB_EVENT_PATH"))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        _annotate(f"{CHECK}: the event that started this job describes no pull request ({exc.__class__.__name__})")
        return 2
    return run(event)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

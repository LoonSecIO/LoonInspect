#!/usr/bin/env python3
"""The outside review check (PR-11, docs/BRANCHING.md §7): a review aid for pull requests that arrive from a fork.

The `Outside review` job runs it once for every pull request into `main`. A pull request whose head branch is in this
repository passes at once and reads nothing else. One from a fork fails, whatever it changes, until an account in the
register's `approvers` has approved the commit the run is for and the check has run again. An approval counts for the
commit it was given on and for no other.

    Usage:  GITHUB_EVENT_PATH=… GH_TOKEN=… .github/scripts/check_outside_review.py

It records which commit the owner approved; it is not a judgement of the change, and it does not look at which files
changed. It reads the pull request's reviews through GitHub's API and never runs the pull request. The job starts on
`pull_request_target`, so the workflow, this script and the register are `main`'s copies and nothing the pull request
carries is checked out.

Running `main`'s copy means no pull request can repair this check for itself, so a pull request from this repository
passes before the register is opened: a register this script cannot read holds back outside pull requests only, never
the change that would mend it. What cannot be read fails, and the message says what could not be read.

The result is of the moment the check ran. GitHub starts no job of this kind when a review is given, changed or dismissed,
so the check runs again by hand: after the approval, and again if the approval is withdrawn. Both messages say so.

Running a run again repeats it as it was started: for the same commit of the pull request, and on the same commit of
`main`, so it reads this script and the register as they were then. A change to either reaches a pull request with its
next event.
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
STATES = {"APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING"}  # every state GitHub gives a review
DECISIVE = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}  # a comment review neither gives an approval nor takes one back
COMMIT = re.compile(r"[0-9a-f]{40}")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
LOGIN = re.compile(r"[A-Za-z0-9_-]+(\[bot\])?")  # how GitHub writes one: these characters, and `[bot]` after an app's
WHERE = "CONTRIBUTING.md › Pull requests from a fork"


class Unreadable(Exception):
    """Something the verdict needs could not be read. An outside pull request then fails; it is never passed unread."""


# ---- the register ----------------------------------------------------------------------


def read_control(path: Path = MANIFEST) -> dict:
    """Whose approval an outside pull request waits for: the register's one `check: outside-review` entry."""
    try:
        import yaml  # here, not at the top: a pull request from this repository passes without it
    except ImportError as exc:
        raise Unreadable("PyYAML is not installed on this runner, so docs/controls.yml cannot be read") from exc
    try:
        manifest = yaml.safe_load(path.read_text())
        found = [c for c in manifest["controls"] if isinstance(c, dict) and c.get("check") == CHECK]
    except (OSError, ValueError, yaml.YAMLError, TypeError, KeyError) as exc:
        raise Unreadable(f"docs/controls.yml could not be read ({exc.__class__.__name__})") from exc
    if len(found) != 1:
        raise Unreadable(f"docs/controls.yml holds {len(found)} `check: {CHECK}` entries; this check reads exactly one")
    control = found[0]
    wrong = _shape_problems(control)
    if wrong:
        raise Unreadable(f"the `check: {CHECK}` entry in docs/controls.yml is not in the shape this check reads: {wrong[0]}")
    return control


def _shape_problems(control: dict) -> list[str]:
    wrong = []
    if not isinstance(control.get("id"), str) or not re.fullmatch(r"[A-Z]+-[0-9]+", control["id"]):
        wrong.append("it has no `id` such as PR-11")
    if control.get("severity") != "block":
        wrong.append("`severity` is not block, and this check has no other mode")
    approvers = control.get("approvers")
    if not isinstance(approvers, list) or not approvers:
        wrong.append("`approvers` names nobody")
    elif not all(_is_account(approver) for approver in approvers):
        wrong.append("an `approvers` line lacks a login or an account id above zero")
    return wrong


def _is_account(held: object) -> bool:
    """How GitHub names an account: a login in the characters it writes one in, and a whole-number account id above zero."""
    if not isinstance(held, dict):
        return False
    login, number = held.get("login"), held.get("id")
    return isinstance(login, str) and LOGIN.fullmatch(login) is not None and type(number) is int and number > 0


# ---- what GitHub answered, held to what the verdict reads ---------------------------------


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
        if not _is_account(user):
            raise Unreadable("GitHub listed a review without saying whose it is, by login and by account id")
        for approver in approvers:
            if (user["id"] == approver["id"]) != (user["login"].casefold() == approver["login"].casefold()):
                raise Unreadable(
                    f"a review is by an account that matches {approver['login']} in the register by login or by account id "
                    "but not by both, so this check cannot say whose it is"
                )
    return rows


# ---- the verdict -----------------------------------------------------------------------


def is_outside(pull: dict) -> bool:
    """A head branch anywhere but the base repository, whose name `_event` has already held to `owner/name`.

    A fork that has since been deleted has no repository to name, and a head repository named in any way but the base's
    own is another repository. Both are outside.
    """
    repo = pull["head"].get("repo")
    name = repo.get("full_name") if isinstance(repo, dict) else None
    return name != pull["base"]["repo"]["full_name"]


def standing(reviews: list[dict], approvers: list[dict], head: str) -> tuple[bool, str]:
    """Whether an approver's latest verdict is an approval of this commit, and the sentence that says where it stands.

    GitHub lists a pull request's reviews in the order they were given. Of one account's reviews the last that gives or
    takes back an approval decides, and a comment after it changes nothing. The commit is compared whole.
    """
    notes = []
    for approver in approvers:
        own = [r for r in reviews if (r.get("user") or {}).get("id") == approver["id"] and r["state"] in DECISIVE]
        if not own:
            continue
        last, commit = own[-1], own[-1].get("commit_id")
        if last["state"] == "APPROVED" and not (isinstance(commit, str) and COMMIT.fullmatch(commit)):
            notes.append(f"GitHub does not say which commit {approver['login']}'s approval was given on, so it stands for none")
        elif last["state"] == "APPROVED" and commit == head:
            return True, f"{approver['login']} approved this commit"
        elif last["state"] == "APPROVED":
            notes.append(
                f"{approver['login']}'s approval is of another commit, {commit}. If that is the pull request's head now, "
                "the run to run again is that commit's, not this one"
            )
        elif last["state"] == "CHANGES_REQUESTED":
            notes.append(f"{approver['login']} has asked for changes, in a review on the pull request")
        else:  # dismissed, and the row no longer says whether it was an approval or a request for changes
            notes.append(f"{approver['login']}'s latest review was dismissed, which leaves no approval standing")
    names = " or ".join(a["login"] for a in approvers)
    return False, "; ".join(notes) if notes else f"{names} has not approved this commit"


def is_the_only_approver(control: dict, pull: dict) -> bool:
    """Whether the account that opened the pull request is every account in `approvers`, by account id.

    GitHub lets nobody approve their own pull request, so one opened from a fork by the only approver can never be
    approved, and no review needs reading to say so.
    """
    user = pull.get("user")
    author = user.get("id") if isinstance(user, dict) else None
    return type(author) is int and all(approver["id"] == author for approver in control["approvers"])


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


def read_reviews(repo: str, number: int) -> list:
    """Every review of the pull request, as GitHub wrote each row. An answer that holds no listing at all is not an empty one."""
    pages = _api(f"repos/{repo}/pulls/{number}/reviews?per_page=100")
    if not pages:
        raise Unreadable("GitHub's API answered the list of reviews with nothing, which is not an empty list")
    rows = []
    for page in pages:
        if not isinstance(page, list):
            raise Unreadable("GitHub's API answered the list of reviews with something that is not a list")
        rows.extend(page)
    return rows


# ---- what it prints --------------------------------------------------------------------


def _show(text: str) -> str:
    """Text this script did not write, as one line of plain characters that the runner reads as text and nothing more.

    The runner takes a workflow command from a line that starts with `::`, and the older `##[name]` form from anywhere in a
    line. So what is printed here keeps no line break or control character, no `%` the runner would decode into one, and
    neither `::` nor `##`.
    """
    plain = json.dumps(str(text), ensure_ascii=True)[1:-1]
    return plain.replace("%", "%25").replace("::", ":\\u003a").replace("##", "#\\u0023")


def _annotate(text: str, kind: str = "error") -> None:
    print(f"::{kind} title=Outside review::{text}")


def _opening(control: dict, head: str) -> str:
    names = " or ".join(a["login"] for a in control["approvers"])
    return (
        f"{control['id']}: this pull request comes from a fork, and one from a fork passes this check only when {names} has "
        f"approved the commit the run is for ({head}), whatever it changes. That is the rule for all of them, not a finding "
        "against this one. "
    )


def _stuck(control: dict, head: str) -> str:
    names = " or ".join(a["login"] for a in control["approvers"])
    return _opening(control, head) + (
        f"It cannot pass from a fork: its author, {names}, is the only account whose approval this check takes, and GitHub "
        "lets nobody approve their own pull request. Open it from a branch in this repository instead; this check reads "
        f"only pull requests that come from a fork. {WHERE} says more."
    )


def _waits(control: dict, where: str, head: str) -> str:
    run = os.environ.get("GITHUB_RUN_ID", "")
    again = f"choose Re-run on this check, or `gh run rerun {run}`" if run.isdigit() else "choose Re-run on this check"
    return _opening(control, head) + (
        f"Where it stands: {where}. No review starts this check: once the commit this run is for is approved, {again}. "
        f"{WHERE} says more."
    )


# ---- running ---------------------------------------------------------------------------


def run(event: dict) -> int:
    pull = event["pull_request"]
    repo = pull["base"]["repo"]["full_name"]
    if not is_outside(pull):
        print(f"ok: the head branch is in {repo}; this check reads only pull requests that come from a fork")
        return 0
    head, cid = pull["head"]["sha"], CHECK
    try:
        control = read_control()
        cid = control["id"]
        if is_the_only_approver(control, pull):
            _annotate(_stuck(control, head))
            return 1
        reviews = checked_reviews(read_reviews(repo, pull["number"]), control["approvers"])
        approved, where = standing(reviews, control["approvers"], head)
    except Unreadable as exc:
        _annotate(
            f"{cid}: this pull request comes from a fork, and the check could not finish reading it, so it does not pass: "
            f"{exc}. Nothing was judged about the change itself. If it was GitHub that could not be read, run the check "
            "again. A run that is run again reads docs/controls.yml as it was on `main` when the run was started, so after "
            "a change there, edit the pull request (its title will do) to start a new run."
        )
        return 1
    except Exception as exc:  # the error's kind and no more: its text could carry something GitHub passed on
        _annotate(
            f"{cid}: this pull request comes from a fork, and the check stopped on an error it does not know "
            f"({exc.__class__.__name__}), so it does not pass. Nothing was judged about the change itself. That is a fault "
            "in the check, not in the pull request: report it with a link to this run."
        )
        return 1
    print(f"read: {len(reviews)} reviews, for commit {head}")
    if approved:
        print(f"{cid}: ok: {where}")
        _annotate(
            f"{cid}: {where} ({head}), so this run passes. The result is of the moment it ran: no review starts this "
            "check, so if that approval is withdrawn, run the check again and it fails.",
            kind="notice",
        )
        return 0
    _annotate(_waits(control, where, head))
    return 1


def _event(path: str | None) -> dict:
    """The event GitHub wrote for this job, held to what `run` reads before it knows where the head branch lives."""
    with open(path or "") as handle:
        event = json.load(handle)
    pull = event["pull_request"]
    here, head, number = pull["base"]["repo"]["full_name"], pull["head"]["sha"], pull["number"]
    if not isinstance(here, str) or not REPOSITORY.fullmatch(here):
        raise ValueError("the base repository is not named as owner/name")
    if not isinstance(head, str) or not COMMIT.fullmatch(head):
        raise ValueError("the head commit is not a commit id")
    if type(number) is not int or number < 1:
        raise ValueError("the pull request has no number")
    return event


def main() -> int:
    try:
        event = _event(os.environ.get("GITHUB_EVENT_PATH"))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        _annotate(
            f"{CHECK}: the event that started this job does not describe a pull request this check can read "
            f"({exc.__class__.__name__}), so it does not pass. The job is meant to start on `pull_request_target`; one "
            "started another way has no pull request to read."
        )
        return 2
    return run(event)


if __name__ == "__main__":
    sys.exit(main())

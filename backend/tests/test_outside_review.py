"""PR-11's outside review check, .github/scripts/check_outside_review.py: planted pull requests, and the workflow that runs it."""

from __future__ import annotations

import importlib.util
import json
import os
import re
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

HERE, FORK = "LoonSecIO/LoonInspect", "someone/LoonInspect"
HEAD, EARLIER = "a" * 40, "b" * 40
NEAR = "a" * 39 + "b"  # another commit, the same as HEAD in all but its last character
OWNER = {"login": "PazDak", "id": 18309415}
STRANGER = {"login": "someone", "id": 7}
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "outside-review.yml"
ASKED = ["gh", "api", "--paginate", f"repos/{HERE}/pulls/1375/reviews?per_page=100"]
ERROR, NOTICE = "::error title=Outside review::", "::notice title=Outside review::"
UNREAD = "PR-11: this pull request comes from a fork, and the check could not finish reading it, so it does not pass: "


def _event(head_repo: object = FORK, author: object = STRANGER, **pull: object) -> dict:
    """The event as GitHub writes it for the job, down to what the script reads. `pull` replaces a field of the pull request."""
    return {
        "pull_request": {
            "number": 1375,
            "user": author,
            "head": {"sha": HEAD, "repo": {"full_name": head_repo}},
            "base": {"ref": "main", "repo": {"full_name": HERE}},
            **pull,
        }
    }


def _review(state: object, commit: object = HEAD, user: object = OWNER) -> dict:
    """A review as GitHub lists one, with fields this check does not read left in beside the three it does."""
    return {"id": 1, "body": "", "state": state, "commit_id": commit, "user": user, "submitted_at": "2026-12-30T00:00:00Z"}


@pytest.fixture
def gh(monkeypatch):
    """`gh` itself, replaced at the process: a test plants what it prints, and every call is held to the one command.

    Nothing between the script and GitHub's rows is replaced, so what a test plants is read the way a live answer is.
    """
    said = SimpleNamespace(out="[]", error=None, calls=0)

    def run(command, **how):
        said.calls += 1
        if command != ASKED or how != {"check": True, "capture_output": True, "encoding": "utf-8", "timeout": 120, "cwd": ROOT}:
            pytest.fail(f"the script ran {command!r} with {how!r}")
        if said.error:
            raise said.error
        return SimpleNamespace(stdout=said.out, stderr="")

    monkeypatch.setattr(review.subprocess, "run", run)
    monkeypatch.setenv("GITHUB_RUN_ID", "4242")
    return said


def _ran(capsys, event: dict, wanted: int) -> str:
    """One run of the check on an event, held to its exit code; what it printed."""
    assert review.run(event) == wanted
    return capsys.readouterr().out


def _one(out: str, kind: str = ERROR) -> str:
    """The run's one annotation of this kind, without its opening."""
    (said,) = [line for line in out.splitlines() if line.startswith(kind)]
    return said.removeprefix(kind)


# ---- the verdict -----------------------------------------------------------------------

OPENING = (
    "PR-11: this pull request comes from a fork, and one from a fork passes this check only when PazDak has approved "
    f"the commit the run is for ({HEAD}), whatever it changes. That is the rule for all of them, not a finding against "
    "this one. "
)
RERUN = (
    "No review starts this check: once the commit this run is for is approved, choose Re-run on this check, or "
    "`gh run rerun 4242`. CONTRIBUTING.md › Pull requests from a fork says more."
)


def _at(commit: str) -> dict:
    """The event of a run started when this commit was the pull request's head."""
    return _event(head={"sha": commit, "repo": {"full_name": FORK}})


def test_a_pull_request_from_this_repository_passes_and_nothing_is_read(gh, monkeypatch, capsys):
    monkeypatch.setattr(review, "read_control", lambda: pytest.fail("the register was opened"))
    out = _ran(capsys, _event(head_repo=HERE), 0)
    assert out == f"ok: the head branch is in {HERE}; this check reads only pull requests that come from a fork\n"
    assert gh.calls == 0


def test_a_pull_request_from_a_fork_waits_for_the_owner_whatever_it_changes(gh, capsys):
    """Nothing about the change is read, so there is no change small enough to pass: the reviews decide, and there are none."""
    assert _one(_ran(capsys, _event(), 1)) == f"{OPENING}Where it stands: PazDak has not approved this commit. {RERUN}"
    assert gh.calls == 1


def test_the_command_to_run_it_again_is_given_only_when_the_run_is_known(gh, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_RUN_ID", "4242; rm -rf .")
    said = _one(_ran(capsys, _event(), 1))
    assert "is approved, choose Re-run on this check. CONTRIBUTING.md" in said and "rm -rf" not in said


def test_the_owners_approval_of_this_commit_passes_and_says_what_the_result_does_not_follow(gh, capsys):
    gh.out = json.dumps([_review("APPROVED")])
    out = _ran(capsys, _event(), 0)
    assert f"read: 1 reviews, for commit {HEAD}\n" in out and "PR-11: ok: PazDak approved this commit\n" in out
    assert _one(out, NOTICE) == (
        f"PR-11: PazDak approved this commit ({HEAD}), so this run passes. The result is of the moment it ran: no "
        "review starts this check, so if that approval is withdrawn, run the check again and it fails."
    )
    assert ERROR not in out


PASSES = {
    "an approval of this commit": [_review("APPROVED")],
    "the owner's login in another case": [_review("APPROVED", user={"login": "pazdak", "id": 18309415})],
    "changes asked for, then an approval": [_review("CHANGES_REQUESTED"), _review("APPROVED")],
    "an earlier review dismissed, then an approval": [_review("DISMISSED"), _review("APPROVED")],
    "an approval of an earlier commit, then of this one": [_review("APPROVED", EARLIER), _review("APPROVED")],
    "an approval, then the owner's comment": [_review("APPROVED"), _review("COMMENTED")],
    "an approval, then the owner's unsent review": [_review("APPROVED"), _review("PENDING")],
    "an approval, then someone else asking for changes": [_review("APPROVED"), _review("CHANGES_REQUESTED", user=STRANGER)],
    "an approval beside a comment by a deleted account": [_review("COMMENTED", user=None), _review("APPROVED")],
}


@pytest.mark.parametrize("what", PASSES)
def test_the_owners_latest_verdict_on_this_commit_is_an_approval(what, gh, capsys):
    gh.out = json.dumps(PASSES[what])
    assert "PR-11: ok: PazDak approved this commit\n" in _ran(capsys, _event(), 0)


def _another(commit: str) -> str:
    return (
        f"PazDak's approval is of another commit, {commit}. If that is the pull request's head now, the run to run again "
        "is that commit's, not this one"
    )


NOT_YET = "PazDak has not approved this commit"
NO_COMMIT = "GitHub does not say which commit PazDak's approval was given on, so it stands for none"
CHANGES = "PazDak has asked for changes, in a review on the pull request"
DISMISSED = "PazDak's latest review was dismissed, which leaves no approval standing"
WAITS = {
    "no review at all": ([], NOT_YET),
    "an approval by someone else": ([_review("APPROVED", user=STRANGER)], NOT_YET),
    "the owner's comment": ([_review("COMMENTED")], NOT_YET),
    "an approval of an earlier commit": ([_review("APPROVED", EARLIER)], _another(EARLIER)),
    "an approval of a commit that differs in its last character": ([_review("APPROVED", NEAR)], _another(NEAR)),
    "an approval of this commit, then of another": ([_review("APPROVED"), _review("APPROVED", EARLIER)], _another(EARLIER)),
    "changes asked for": ([_review("CHANGES_REQUESTED")], CHANGES),
    "an approval, then changes asked for": ([_review("APPROVED"), _review("CHANGES_REQUESTED")], CHANGES),
    "a review since dismissed, whichever kind it was": ([_review("DISMISSED")], DISMISSED),
    "an approval, then a later review dismissed": ([_review("APPROVED"), _review("DISMISSED")], DISMISSED),
    "an approval with no commit": ([_review("APPROVED", None)], NO_COMMIT),
    "an approval with a commit that is not one": ([_review("APPROVED", "unreadable")], NO_COMMIT),
    "an approval with a shortened commit": ([_review("APPROVED", HEAD[:39])], NO_COMMIT),
    "an approval with a commit that is not text": ([_review("APPROVED", 7)], NO_COMMIT),
}


@pytest.mark.parametrize("what", WAITS)
def test_anything_but_the_owners_approval_of_this_commit_waits_and_the_whole_message_says_where(what, gh, capsys):
    """The whole annotation, state by state: it tells nobody to approve, and it says what turns the check once someone has."""
    rows, where = WAITS[what]
    gh.out = json.dumps(rows)
    assert _one(_ran(capsys, _event(), 1)) == f"{OPENING}Where it stands: {where}. {RERUN}"


def test_an_approval_withdrawn_without_a_push_fails_the_next_run(gh, capsys):
    """No review starts the check, so the passed result stands until it is run again. Run again, it reads the withdrawal."""
    gh.out = json.dumps([_review("APPROVED")])
    _ran(capsys, _event(), 0)
    gh.out = json.dumps([_review("APPROVED"), _review("CHANGES_REQUESTED")])
    assert f"Where it stands: {CHANGES}." in _one(_ran(capsys, _event(), 1))
    gh.out = json.dumps([_review("DISMISSED")])
    assert f"Where it stands: {DISMISSED}." in _one(_ran(capsys, _event(), 1))


def test_an_approval_counts_for_its_commit_and_for_no_other(gh, capsys):
    """Approve one commit, push another, put the branch back: the first commit's run passes on the approval it was given."""
    gh.out = json.dumps([_review("APPROVED", HEAD)])
    _ran(capsys, _at(HEAD), 0)
    assert f"Where it stands: {_another(HEAD)}." in _one(_ran(capsys, _at(EARLIER), 1))
    assert f"Where it stands: {_another(HEAD)}." in _one(_ran(capsys, _at(NEAR), 1))
    _ran(capsys, _at(HEAD), 0)


def test_a_branch_put_back_passes_only_while_that_approval_is_still_the_latest(gh, capsys):
    """Approve one commit, then another, then put the branch back: the latest approval is the other commit's, so it waits."""
    gh.out = json.dumps([_review("APPROVED", HEAD), _review("APPROVED", EARLIER)])
    assert f"Where it stands: {_another(EARLIER)}." in _one(_ran(capsys, _at(HEAD), 1))
    _ran(capsys, _at(EARLIER), 0)


def test_an_older_run_run_again_says_whose_run_to_run_again(gh, capsys):
    """A run started before a push answers for the commit it was started for, and points at the approved commit's own run."""
    gh.out = json.dumps([_review("APPROVED", HEAD)])
    said = _one(_ran(capsys, _at(EARLIER), 1))
    assert f"has approved the commit the run is for ({EARLIER}), whatever it changes." in said
    assert f"If that is the pull request's head now, the run to run again is that commit's, not this one. {RERUN}" in said


STUCK = (
    "It cannot pass from a fork: its author, PazDak, is the only account whose approval this check takes, and GitHub "
    "lets nobody approve their own pull request. Open it from a branch in this repository instead; this check reads "
    "only pull requests that come from a fork. CONTRIBUTING.md › Pull requests from a fork says more."
)


@pytest.mark.parametrize("author", [OWNER, {"login": "renamed", "id": 18309415}])
def test_the_owners_own_fork_is_told_the_route_before_any_review_is_asked_for(author, gh, capsys):
    """No review can make it pass, so none is read: a list of reviews that could not be read changes nothing here."""
    gh.error = RuntimeError("the reviews were asked for")
    assert _one(_ran(capsys, _event(author=author), 1)) == OPENING + STUCK
    assert gh.calls == 0


@pytest.mark.parametrize("author", [None, "PazDak", {"login": "PazDak"}, {"login": "PazDak", "id": "18309415"}])
def test_an_author_github_does_not_name_by_account_id_is_not_taken_for_the_owner(author, gh, capsys):
    assert f"Where it stands: {NOT_YET}." in _one(_ran(capsys, _event(author=author), 1))
    assert gh.calls == 1


# ---- a review the check cannot read ----------------------------------------------------

NO_STATE = "GitHub listed a review in a state this check does not know"
NO_ACCOUNT = "GitHub listed a review that gives or takes back an approval with no account behind it"
NOBODY = "GitHub listed a review without saying whose it is, by login and by account id"
HALF = "a review is by an account that matches PazDak in the register by login or by account id but not by both"
UNREADABLE = {
    "no state": (_review(None), NO_STATE),
    "a state in another case": (_review("approved"), NO_STATE),
    "a state GitHub does not use": (_review("MERGED"), NO_STATE),
    "a state that is not text": (_review(7), NO_STATE),
    "a row that is not a review": ("APPROVED", NO_STATE),
    "an empty row": (None, NO_STATE),
    "an approval by no account": (_review("APPROVED", user=None), NO_ACCOUNT),
    "changes asked for by no account": (_review("CHANGES_REQUESTED", user=None), NO_ACCOUNT),
    "a dismissed review by no account": (_review("DISMISSED", user=None), NO_ACCOUNT),
    "a blank login and account zero": (_review("CHANGES_REQUESTED", user={"login": "", "id": 0}), NOBODY),
    "a login and account zero": (_review("CHANGES_REQUESTED", user={"login": "someone", "id": 0}), NOBODY),
    "an account id below zero": (_review("CHANGES_REQUESTED", user={"login": "someone", "id": -3}), NOBODY),
    "a login with a space in it": (_review("COMMENTED", user={"login": "some one", "id": 7}), NOBODY),
    "a login and no account id": (_review("CHANGES_REQUESTED", user={"login": "PazDak"}), NOBODY),
    "an account id and no login": (_review("CHANGES_REQUESTED", user={"id": 18309415}), NOBODY),
    "an account id written as text": (_review("CHANGES_REQUESTED", user={"login": "PazDak", "id": "18309415"}), NOBODY),
    "an account id that is a yes": (_review("CHANGES_REQUESTED", user={"login": "someone", "id": True}), NOBODY),
    "an account that is only a name": (_review("CHANGES_REQUESTED", user="PazDak"), NOBODY),
    "the owner's login on another account": (_review("CHANGES_REQUESTED", user={"login": "PazDak", "id": 7}), HALF),
    "the owner's account under another login": (_review("CHANGES_REQUESTED", user={"login": "renamed", "id": 18309415}), HALF),
}


@pytest.mark.parametrize("first", [True, False], ids=["before the approval", "after the approval"])
@pytest.mark.parametrize("what", UNREADABLE)
def test_a_review_that_cannot_be_read_never_leaves_an_approval_standing(what, first, gh, capsys):
    row, why = UNREADABLE[what]
    gh.out = json.dumps([row, _review("APPROVED")] if first else [_review("APPROVED"), row])
    said = _one(_ran(capsys, _event(), 1))
    assert said.startswith(UNREAD + why) and "Nothing was judged about the change itself." in said


# ---- what GitHub is asked, and what it answers ------------------------------------------


def test_every_page_of_the_reviews_is_read_however_gh_writes_them(gh, capsys):
    """`gh --paginate` writes a listing's pages as one list or as one list after another, by version."""
    approval, changes = json.dumps([_review("APPROVED")]), json.dumps([_review("CHANGES_REQUESTED")])
    both = json.dumps([_review("APPROVED"), _review("CHANGES_REQUESTED")])
    for pages in (approval + changes, approval + "\n" + changes + "\n", both):
        gh.out = pages
        assert f"Where it stands: {CHANGES}." in _one(_ran(capsys, _event(), 1))
    gh.out = changes + "\n" + approval
    assert "read: 2 reviews" in _ran(capsys, _event(), 0)


NOTHING = "GitHub's API answered the list of reviews with nothing, which is not an empty list"
NO_LIST = "GitHub's API answered the list of reviews with something that is not a list"
NO_JSON = "GitHub's API answered with something that is not JSON"
ANSWERS = {
    "nothing": ("", NOTHING),
    "blank lines": (" \n\t\r\n", NOTHING),
    "an error document": ('{"message": "Not Found"}', NO_LIST),
    "a null": ("null", NO_LIST),
    "a list and then an error": ('[] {"message": "x"}', NO_LIST),
    "text": ("Not Found", NO_JSON),
    "a list cut short": ('[{"state": "APPROVED"', NO_JSON),
}


@pytest.mark.parametrize("what", ANSWERS)
def test_an_answer_that_is_not_a_listing_of_reviews_fails(what, gh, capsys):
    gh.out, why = ANSWERS[what]
    assert _one(_ran(capsys, _event(), 1)).startswith(UNREAD + why + ". ")


def test_a_failed_read_says_what_running_again_reaches_and_what_it_does_not(gh, capsys):
    """A run that is run again repeats the run as it was started, on the same commit of main, so it reads the same register."""
    gh.out = ""
    assert _one(_ran(capsys, _event(), 1)) == (
        f"{UNREAD}{NOTHING}. Nothing was judged about the change itself. If it was GitHub that could not be read, run "
        "the check again. A run that is run again reads docs/controls.yml as it was on `main` when the run was started, "
        "so after a change there, edit the pull request (its title will do) to start a new run."
    )


REFUSALS = {
    "gh is missing": (FileNotFoundError("gh"), "the `gh` command is not on this runner, so GitHub could not be asked"),
    "no answer": (subprocess.TimeoutExpired("gh", 120), "GitHub's API did not answer within two minutes"),
    "a refusal": (
        subprocess.CalledProcessError(1, "gh", stderr="warning\ngh: Not Found (HTTP 404)\n"),
        "GitHub's API refused the read (gh: Not Found (HTTP 404))",
    ),
    "a refusal with no words": (
        subprocess.CalledProcessError(1, "gh", stderr=""),
        "GitHub's API refused the read (no reason given)",
    ),
    "bytes that are not text": (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x"), NO_JSON),
}


@pytest.mark.parametrize("what", REFUSALS)
def test_a_read_that_fails_says_which_way_it_failed(what, gh, capsys):
    gh.error, why = REFUSALS[what]
    assert _one(_ran(capsys, _event(), 1)).startswith(UNREAD + why + ". ")


HOSTILE = [
    "x\n::error::boom",
    "50%0A::warning::x",
    "a ##[group]b",
    "::set-output name=x::y",
    "tab\there \x1b[31m",
    "caf\u00e9 \u2028 \x85",
]


@pytest.mark.parametrize("text", HOSTILE)
def test_words_the_script_did_not_write_are_printed_as_one_plain_line(text, gh, capsys):
    """The runner reads `::name::` at the start of a line and `##[name]` anywhere in one as a command, and decodes `%0A`."""
    shown = review._show(text)
    assert shown.isascii() and shown.isprintable() and "::" not in shown and "##" not in shown
    assert "%" not in shown.replace("%25", "")
    gh.error = subprocess.CalledProcessError(1, "gh", stderr=text)
    out = _ran(capsys, _event(), 1)
    assert out.count("\n") == 1 and out.count("::") == 2 and "##" not in out


def test_an_error_the_check_does_not_know_fails_and_prints_its_kind_alone(gh, capsys):
    gh.error = RuntimeError("::warning::words from somewhere else")
    said = _one(_ran(capsys, _event(), 1))
    assert said.startswith(
        "PR-11: this pull request comes from a fork, and the check stopped on an error it does not know (RuntimeError)"
    )
    assert "somewhere else" not in said


# ---- where the head branch lives -------------------------------------------------------

ELSEWHERE = {
    "a fork": {"sha": HEAD, "repo": {"full_name": FORK}},
    "a fork since deleted": {"sha": HEAD, "repo": None},
    "this repository's name in another case": {"sha": HEAD, "repo": {"full_name": HERE.lower()}},
    "a repository with no name": {"sha": HEAD, "repo": {}},
    "a repository given as its name alone": {"sha": HEAD, "repo": HERE},
    "a name that is not text": {"sha": HEAD, "repo": {"full_name": 7}},
    "no repository at all": {"sha": HEAD},
}


@pytest.mark.parametrize("what", ELSEWHERE)
def test_a_head_branch_not_named_exactly_as_this_repository_is_outside(what, gh, capsys):
    assert f"Where it stands: {NOT_YET}." in _one(_ran(capsys, _event(head=ELSEWHERE[what]), 1))
    assert gh.calls == 1


def _main(tmp_path, monkeypatch, written: str | None) -> int:
    path = tmp_path / "event.json"
    if written is not None:
        path.write_text(written)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    return review.main()


def test_the_job_reads_the_event_github_wrote_for_it(tmp_path, monkeypatch, gh):
    assert _main(tmp_path, monkeypatch, json.dumps(_event(head_repo=HERE))) == 0
    assert _main(tmp_path, monkeypatch, json.dumps(_event())) == 1
    gh.out = json.dumps([_review("APPROVED")])
    assert _main(tmp_path, monkeypatch, json.dumps(_event())) == 0


def _named(here: object, there: object) -> str:
    return json.dumps(_event(head={"sha": HEAD, "repo": {"full_name": there}}, base={"ref": "main", "repo": {"full_name": here}}))


NO_EVENT = {
    "no file": None,
    "not JSON": "pull_request",
    "no pull request": "{}",
    "a pull request that is not one": json.dumps({"pull_request": None}),
    "both repositories without a name": _named("", ""),
    "both repositories with the same name that is not owner/name": _named("LoonInspect", "LoonInspect"),
    "both repositories named with a line break": _named("a/b\n::notice::x", "a/b\n::notice::x"),
    "both repositories named by a number": _named(7, 7),
    "both repositories unnamed": _named(None, None),
    "no base repository": json.dumps(_event(base={"ref": "main"})),
    "no head": json.dumps(_event(head=None)),
    "a head commit that is a branch name": json.dumps(_event(head={"sha": "main", "repo": {"full_name": FORK}})),
    "a head commit cut short": json.dumps(_event(head={"sha": HEAD[:39], "repo": {"full_name": FORK}})),
    "no head commit": json.dumps(_event(head={"repo": {"full_name": FORK}})),
    "a number written as text": json.dumps(_event(number="1375")),
    "a number that is a yes": json.dumps(_event(number=True)),
    "number zero": json.dumps(_event(number=0)),
    "no number": json.dumps(_event(number=None)),
}
NO_PULL = "outside-review: the event that started this job does not describe a pull request this check can read ("


@pytest.mark.parametrize("what", NO_EVENT)
def test_an_event_that_names_no_pull_request_fails_before_anyone_is_taken_for_inside(what, tmp_path, monkeypatch, gh, capsys):
    """Two names that are equal and empty are not the same repository, so the exemption is never reached on them."""
    assert _main(tmp_path, monkeypatch, NO_EVENT[what]) == 2
    out = capsys.readouterr().out
    assert _one(out).startswith(NO_PULL)
    assert out.count("\n") == 1 and "ok:" not in out and gh.calls == 0


def test_a_job_started_with_no_event_fails(monkeypatch, gh, capsys):
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    assert review.main() == 2
    assert "(FileNotFoundError)" in _one(capsys.readouterr().out)


# ---- the register ----------------------------------------------------------------------


def test_the_register_names_the_owner_by_login_and_by_account_id_and_lists_no_paths():
    control = review.read_control()
    assert (control["id"], control["check"], control["severity"]) == ("PR-11", "outside-review", "block")
    assert control["approvers"] == [OWNER] and "paths" not in control


GOOD = {"id": "PR-11", "check": "outside-review", "severity": "block", "approvers": [OWNER]}
NOBODY_NAMED, HALF_NAMED = "`approvers` names nobody", "an `approvers` line lacks a login or an account id above zero"
MISSHAPEN = {
    "no approvers": ({"approvers": None}, NOBODY_NAMED),
    "an empty list of approvers": ({"approvers": []}, NOBODY_NAMED),
    "approvers as one name": ({"approvers": "PazDak"}, NOBODY_NAMED),
    "an approver as a name alone": ({"approvers": ["PazDak"]}, HALF_NAMED),
    "an approver with a blank login": ({"approvers": [{"login": "", "id": 18309415}]}, HALF_NAMED),
    "an approver with a space before the login": ({"approvers": [{"login": " PazDak", "id": 18309415}]}, HALF_NAMED),
    "an approver whose login is a command": ({"approvers": [{"login": "Paz::Dak", "id": 18309415}]}, HALF_NAMED),
    "an approver with account zero": ({"approvers": [{"login": "PazDak", "id": 0}]}, HALF_NAMED),
    "an approver with an account below zero": ({"approvers": [{"login": "PazDak", "id": -1}]}, HALF_NAMED),
    "an approver whose account is a yes": ({"approvers": [{"login": "PazDak", "id": True}]}, HALF_NAMED),
    "an approver whose account is text": ({"approvers": [{"login": "PazDak", "id": "18309415"}]}, HALF_NAMED),
    "a second approver half named": ({"approvers": [OWNER, {"login": "other"}]}, HALF_NAMED),
    "a severity that does not block": ({"severity": "warn"}, "`severity` is not block, and this check has no other mode"),
    "no id": ({"id": None}, "it has no `id` such as PR-11"),
    "an id with a line break in it": ({"id": "PR-11\n::notice::x"}, "it has no `id` such as PR-11"),
}


def _register(tmp_path, *entries: dict) -> Path:
    path = tmp_path / "controls.yml"
    path.write_text(json.dumps({"controls": [{"id": "PR-01", "severity": "block"}, *entries]}))  # JSON is YAML too
    return path


def test_a_register_entry_in_shape_is_read(tmp_path):
    assert review.read_control(_register(tmp_path, GOOD)) == GOOD


@pytest.mark.parametrize("what", MISSHAPEN)
def test_a_register_entry_out_of_shape_is_refused(what, tmp_path):
    change, why = MISSHAPEN[what]
    with pytest.raises(review.Unreadable) as refused:
        review.read_control(_register(tmp_path, {**GOOD, **change}))
    assert (
        str(refused.value)
        == f"the `check: outside-review` entry in docs/controls.yml is not in the shape this check reads: {why}"
    )


def test_the_register_holds_exactly_one_entry_for_this_check(tmp_path):
    for entries, count in (((), 0), ((GOOD, GOOD), 2)):
        with pytest.raises(
            review.Unreadable, match=f"holds {count} `check: outside-review` entries; this check reads exactly one"
        ):
            review.read_control(_register(tmp_path, *entries))


UNREADABLE_REGISTERS = {
    "no file": (None, "FileNotFoundError"),
    "a list never closed": (b"controls: [\n", "ParserError"),
    "controls that are not a list": (b"controls: 7\n", "TypeError"),
    "a list where the register should be": (b"[]\n", "TypeError"),
    "an empty file": (b"", "TypeError"),
    "bytes that are not text": (b"\xff\xfe", "UnicodeDecodeError"),
}


@pytest.mark.parametrize("what", UNREADABLE_REGISTERS)
def test_a_register_that_cannot_be_read_says_how(what, tmp_path):
    written, kind = UNREADABLE_REGISTERS[what]
    path = tmp_path / "controls.yml"
    if written is not None:
        path.write_bytes(written)
    with pytest.raises(review.Unreadable, match=re.escape(f"docs/controls.yml could not be read ({kind})")):
        review.read_control(path)


def test_a_register_the_check_cannot_read_holds_back_outside_pull_requests_only(tmp_path, monkeypatch, gh, capsys):
    """No pull request can mend the check for itself, so one from this repository never waits on the register."""
    gh.out = json.dumps([_review("APPROVED")])
    read, broken = review.read_control, _register(tmp_path, {**GOOD, "approvers": []})
    monkeypatch.setattr(review, "read_control", lambda: read(broken))
    said = _one(_ran(capsys, _event(), 1))
    assert said.startswith("outside-review: this pull request comes from a fork, and the check could not finish reading it")
    assert "`approvers` names nobody" in said and gh.calls == 0
    _ran(capsys, _event(head_repo=HERE), 0)


def test_a_runner_without_pyyaml_fails_an_outside_pull_request_and_says_so(monkeypatch, gh, capsys):
    monkeypatch.setitem(sys.modules, "yaml", None)
    assert "PyYAML is not installed on this runner, so docs/controls.yml cannot be read" in _one(_ran(capsys, _event(), 1))
    _ran(capsys, _event(head_repo=HERE), 0)


# ---- the workflow that runs it ----------------------------------------------------------

# The workflow, comment lines and blank lines aside. The checkout's pin is the one line read by a pattern, since the
# pin moves when the action is updated.
ONLY = """\
name: Outside review
on:
  pull_request_target:
    branches: [main]
    types: [opened, reopened, synchronize, edited]
permissions:
  contents: read
  pull-requests: read
jobs:
  outside-review:
    name: Outside review
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@PIN
        with:
          persist-credentials: false
      - name: The owner's approval of a pull request from a fork (PR-11)
        env:
          GH_TOKEN: ${{ github.token }}
        run: .github/scripts/check_outside_review.py
"""
PIN = re.compile(r"      - uses: actions/checkout@[0-9a-f]{40} # v[0-9]+(\.[0-9]+){0,2}")
TRIGGER_KEY = {"on:", '"on":', "'on':"}  # bare, a YAML 1.1 reader takes this one key for a yes, so it is also written quoted


def _is_the_line(got: str, line: str) -> bool:
    if line.endswith("@PIN"):
        return PIN.fullmatch(got) is not None
    return got in TRIGGER_KEY if line == "on:" else got == line


def _is_the_workflow(text: str) -> bool:
    """Whether a workflow's text is the one workflow this check runs from, line for line.

    Every line that is not a comment or blank is compared as text, so nothing rests on how a YAML reader takes a key or a
    value: a line added, dropped or reworded is a difference, whether it switches the job off, lets it fail, or has
    something else run in the script's place. The whole text holds one expression, the token, comments included.
    """
    if not all(ch == "\n" or ch.isprintable() for ch in text):
        return False  # a carriage return, a tab or another line break, which a YAML reader could take as a new line
    kept = [line.rstrip(" ") for line in text.split("\n") if line.strip(" ") and not line.lstrip(" ").startswith("#")]
    want = ONLY.splitlines()
    same = len(kept) == len(want) and all(_is_the_line(got, line) for got, line in zip(kept, want, strict=True))
    return same and re.findall(r"\$\{\{(.*?)\}\}", text) == [" github.token "] and "secrets." not in text


def test_the_workflow_reads_the_pull_request_and_runs_nothing_of_it():
    """No `ref` and no `repository` on the checkout: on this trigger the default is main, and that is all the job holds."""
    assert _is_the_workflow(WORKFLOW.read_text())


def _with(old: str, new: str):
    return lambda text: text.replace(old, new, 1)


TRIGGER_LINE = re.compile(r"""(?m)^(on|"on"|'on'):$""")  # the trigger key's line, however this workflow writes it


def _trigger_as(key: str):
    return lambda text: TRIGGER_LINE.sub(lambda line: key, text, count=1)


def _before_the_trigger(lines: str):
    return lambda text: TRIGGER_LINE.sub(lambda line: lines + line.group(0), text, count=1)


STRAYS = {
    "the trigger written as another key": _trigger_as("true:"),
    "the trigger written as a yes": _trigger_as("yes:"),
    "the trigger in quotes of another kind": _trigger_as("`on`:"),
    "the job switched off": _with("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    if: false\n"),
    "the job allowed to fail": _with("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    continue-on-error: true\n"),
    "a shell that runs something else": _with("    steps:\n", "    defaults:\n      run:\n        shell: echo {0}\n    steps:\n"),
    "a failure swallowed in the command": _with("check_outside_review.py\n", "check_outside_review.py || true\n"),
    "another command": _with("        run: .github/", "        run: echo .github/"),
    "a step before the check": _with("      - name: ", "      - run: exit 0\n      - name: "),
    "the pull request checked out": _with(
        "persist-credentials: false\n", "persist-credentials: false\n          ref: refs/pull/1/head\n"
    ),
    "the token left in the checkout": _with("persist-credentials: false", "persist-credentials: true"),
    "a token that can write": _with("  contents: read\n", "  contents: write\n"),
    "another trigger beside it": _with("  pull_request_target:\n", "  pull_request:\n  pull_request_target:\n"),
    "an event it no longer runs on": _with("synchronize, ", ""),
    "another branch": _with("branches: [main]", "branches: [release]"),
    "another name for the check": _with("    name: Outside review\n", "    name: Outside review (2)\n"),
    "an action that is not pinned": lambda text: re.sub(r"actions/checkout@[0-9a-f]{40}", "actions/checkout@v7", text),
    "a second expression": _with(
        "          GH_TOKEN: ", "          TITLE: ${{ github.event.pull_request.title }}\n          GH_TOKEN: "
    ),
    "an expression in a comment": _before_the_trigger("# ${{ github.event.pull_request.title }}\n"),
    "a secret": _with("${{ github.token }}", "${{ secrets.RELEASE_TOKEN }}"),
    "a line after a carriage return in a comment": _before_the_trigger("# note\r    if: false\n"),
    "a line indented another way": _with("    timeout-minutes: 5\n", "      timeout-minutes: 5\n"),
}


SPELLINGS = ["on:", '"on":', "'on':"]  # the workflow as it is written, and as it would read with the key in quotes


@pytest.mark.parametrize("key", SPELLINGS)
def test_the_trigger_key_may_be_written_bare_or_in_quotes(key):
    assert _is_the_workflow(_trigger_as(key)(WORKFLOW.read_text()))


@pytest.mark.parametrize("key", SPELLINGS)
@pytest.mark.parametrize("what", STRAYS)
def test_a_workflow_that_differs_in_any_line_is_not_this_one(what, key):
    text = _trigger_as(key)(WORKFLOW.read_text())
    strayed = STRAYS[what](text)
    assert strayed != text and not _is_the_workflow(strayed)


@pytest.mark.parametrize("key", SPELLINGS)
def test_a_comment_or_a_blank_line_changes_nothing_the_workflow_does(key):
    text = _trigger_as(key)(WORKFLOW.read_text())
    noted = _before_the_trigger("\n# a note for the next reader\n")(text)
    assert noted != text and _is_the_workflow(noted)


def _events(text: str) -> set[str]:
    """The events a workflow starts on, as a YAML reader decodes them: one name, a list of names, or a mapping by name.

    PyYAML reads YAML 1.1, where a bare `on` is the boolean true, so the key is looked for under both spellings.
    """
    doc = yaml.safe_load(text)
    found = set()
    for key in ("on", True):
        on = doc.get(key) if isinstance(doc, dict) else None
        found |= {on} if isinstance(on, str) else {name for name in on or () if isinstance(name, str)}
    return found


EVENT_FORMS = {
    "one name": ("on: pull_request_target\n", True),
    "a list": ("on: [push, pull_request_target]\n", True),
    "a mapping": ("on:\n  pull_request_target:\n    branches: [main]\n", True),
    "quoted keys": ('"on":\n  "pull_request_target": {}\n', True),
    "a key written with an escape": ('on:\n  "pull_request\\u005ftarget": {}\n', True),
    "a name written with an escape": ('on: ["pull_request\\x5ftarget"]\n', True),
    "a mapping given by reference": ("x: &events {pull_request_target: {}}\non: *events\n", True),
    "a comment that names it": ("# not pull_request_target\non: [pull_request]\n", False),
    "a step that names it": ("on: push\njobs:\n  a:\n    steps:\n      - run: echo pull_request_target\n", False),
    "another event": ("on:\n  pull_request:\n", False),
}


@pytest.mark.parametrize("what", EVENT_FORMS)
def test_a_workflows_events_are_read_as_yaml_decodes_them(what):
    text, uses = EVENT_FORMS[what]
    assert ("pull_request_target" in _events(text)) == uses


def test_one_workflow_runs_beside_a_pull_request_with_this_repositorys_own_standing():
    """`pull_request_target` runs main's copy with main's token in reach, beside a contributor's pull request.

    It is the one trigger where running the pull request's code would hand that standing to whoever wrote it. So one
    workflow starts on it, and the tests above hold that workflow to reading only.
    """
    using = [path.name for path in sorted(WORKFLOWS.glob("*.y*ml")) if "pull_request_target" in _events(path.read_text())]
    assert using == [WORKFLOW.name]


def test_the_script_is_a_file_the_workflow_can_run_by_name():
    """The step names the file and no interpreter, so the file names its own and is marked to run."""
    assert SCRIPT.read_text().startswith("#!/usr/bin/env python3\n")
    assert os.access(SCRIPT, os.X_OK)


def _program(tmp_path, event: str, printed: str = "[]") -> subprocess.CompletedProcess:
    """The file run by its name, as the workflow's step runs it, with a `gh` on the path that prints what is planted."""
    tools = tmp_path / "bin"
    tools.mkdir(exist_ok=True)
    (tools / "gh").write_text('#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$GH_ASKED"\nprintf \'%s\' "$GH_PRINTS"\n')
    (tools / "gh").chmod(0o755)
    (tmp_path / "event.json").write_text(event)
    env = {
        **os.environ,
        "PATH": os.pathsep.join([str(tools), str(Path(sys.executable).parent), os.environ.get("PATH", "")]),
        "GITHUB_EVENT_PATH": str(tmp_path / "event.json"),
        "GH_ASKED": str(tmp_path / "asked"),
        "GH_PRINTS": printed,
    }
    return subprocess.run([str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60, check=False)


def test_the_file_run_as_a_program_exits_with_its_verdict(tmp_path):
    """The step is the file's name and nothing after it, so the exit status of the file is the result of the check."""
    refused = _program(tmp_path, json.dumps(_event()))
    assert refused.returncode == 1 and f"{ERROR}PR-11: this pull request comes from a fork" in refused.stdout
    assert (tmp_path / "asked").read_text() == " ".join(ASKED[1:]) + "\n"
    assert _program(tmp_path, json.dumps(_event()), json.dumps([_review("APPROVED")])).returncode == 0
    assert _program(tmp_path, json.dumps(_event(head_repo=HERE))).returncode == 0
    assert _program(tmp_path, "{}").returncode == 2


def test_the_register_says_active_only_while_the_workflow_is_there():
    assert (review.read_control()["status"] == "active") == WORKFLOW.exists()

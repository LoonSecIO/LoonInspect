"""Findings without a database (#1169): where a fact is from one run to the next and that its
arguments come from the trail's text, what of a list is not a fact about the fleet, the kinds of
finding, the kept measured runs replayed as three days, which outcome words are a miss, and that
one function hands out a finding."""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from app.agent import bridge, findings, orders, run, runs
from app.mcp import tools as mcp_tools
from app.models.schema import AgentFinding

_APP = Path(__file__).resolve().parents[2] / "app"
_MEASURED = Path(__file__).resolve().parent / "measured" / "2026-12" / "runs"
_MEASURED_AGAIN = Path(__file__).resolve().parent / "measured" / "2026-12-score" / "runs"


def _ran(**ran: Any) -> str:
    """What a call ran with, as the trail keeps it: text."""
    return run._kept(ran)


def _kept(returned: dict, ran: str | None) -> dict:
    """A returned fact as an order keeps it, by the product's own function. `ran` is its call's text on the trail."""
    [kept] = orders.kept_facts({"facts": [returned]}, [{"call": returned["call"], "tool": returned["tool"], "ran": ran}])
    return kept


def _fact(record: str, field: str, value: Any, *, kind="value", tool="get_device", call=1, **ran: Any) -> dict:
    """A fact as an order keeps it. `ran` is what its call ran with. The fact is as a run returns
    one, with no arguments of its own (`run._returned`), and is given the trail's text."""
    text = _ran(**ran)
    returned = {
        "kind": kind, "record": record, "field": field, "value": value, "coverage": {}, "text": f"{record}: {field} is {value}",
        "source": f"call {call}: {tool} {text}", "call": call, "tool": tool, "arguments": {},
    }  # fmt: skip
    return _kept(returned, text)


def _total(value: int, *, call: int = 1, kind: str = "count", **asked: Any) -> dict:
    """A list's own count, named by its call as the check names it."""
    return _fact(f"list_devices (call {call})", "total", value, kind=kind, tool="list_devices", call=call, **asked)


SERIAL = _fact("syn-eng-07", "serialNumber", "SYNENG007", device_id="syn-eng-07")
OLD_MACS = {"os_version": "26.0", "os_version_operator": "lt"}


def _read(**ran: Any) -> dict:
    """How a value was read, as a change keeps it: the call's text, and no zero that leaves something out."""
    return {"ran": _ran(**ran), "coverage": {}}


ONE_MAC = _read(device_id="syn-eng-07")


def test_a_place_holds_the_arguments_and_neither_the_call_number_nor_the_page() -> None:
    first = _total(4, call=1, page_size=1, **OLD_MACS)
    later = _total(4, call=3, page=2, page_size=25, after="b2Zmc2V0", **OLD_MACS)
    assert findings.place(first) == findings.place(later)
    assert findings.place(first) == ("list_devices", json.dumps(OLD_MACS, sort_keys=True), "list_devices", "total")
    assert findings.place(_total(4, department="Finance")) != findings.place(first)  # another list
    # The page's arguments are the bridge's own, so a new one there is left out here too.
    assert bridge._PLACE == findings.PAGING


def test_a_place_s_arguments_are_the_trail_s_text_and_never_the_fact_s_own() -> None:
    """A run returns a fact with no arguments, and an order keeps what its call ran with as the
    trail's text. The place is read from that text, whatever order it writes the arguments in."""
    assert SERIAL["arguments"] == {} and SERIAL["ran"] == '{"device_id":"syn-eng-07"}'
    assert findings.place(SERIAL)[1] == json.dumps({"device_id": "syn-eng-07"})

    one_way = _total(4, os_version="26.0", os_version_operator="lt", page_size=50)
    another = _total(4, call=2, page=1, page_size=25, os_version_operator="lt", os_version="26.0")
    assert one_way["ran"] != another["ran"] and findings.place(one_way) == findings.place(another)
    assert findings.compare([one_way], [another]) is None

    # Arguments on the fact itself, as the check writes them before a run returns, place nothing.
    assert findings.place({**one_way, "arguments": {"department": "Finance"}}) == findings.place(one_way)
    # Two lists are two places, so a count beside another list's count is no change: the measured case.
    fewer = _total(1, department="Finance", **OLD_MACS)
    kind, changes = findings.compare([one_way], [fewer])
    assert kind == findings.STATED_DIFFERENTLY
    assert {(change["before"], change["after"]) for change in changes} == {(4, None), (None, 1)}


def _unplaced(value: Any, ran: str | None, *, call: int = 1) -> dict:
    """A list's count whose call the trail holds as `ran`, which is not the whole of its arguments."""
    returned = {**_total(value, call=call), "source": f"call {call}: list_devices {ran}"}
    del returned["ran"]
    return _kept(returned, ran)


CUT = run._kept({"names": ["syn-eng-07"] * 200})  # longer than the trail keeps: cut, and no longer JSON


@pytest.mark.parametrize(
    "ran", [CUT, "…", None, "[1]", '"26.0"', "not JSON"], ids=["cut", "too deep", "missing", "a list", "a word", "no JSON"]
)
def test_arguments_that_are_not_whole_make_a_place_that_never_says_changed(ran: str | None) -> None:
    """The trail cuts what a call ran with at its limit, and the text is then no longer JSON. What
    list such a call read cannot be known, so its place is the text as it stands, and a value that
    differs there is stated differently: it is never called a change."""
    assert len(CUT) == run.TRAIL_CHARS and CUT.endswith("…")
    where = findings.place(_unplaced(4, ran))
    assert where == ("list_devices", findings.NOT_WHOLE + (ran or ""), "list_devices", "total") and not findings._whole(where)

    assert findings.compare([_unplaced(4, ran)], [_unplaced(4, ran, call=3)]) is None  # the same text, the same count
    kind, [change] = findings.compare([_unplaced(4, ran)], [_unplaced(5, ran)])
    assert (kind, change["before"], change["after"]) == (findings.STATED_DIFFERENTLY, 4, 5)
    assert (change["before_read"], change["after_read"]) == ({"ran": ran, "coverage": {}},) * 2  # the text, as it was

    # It is not taken for the list with no arguments, and beside a real change it is still not one.
    assert where != findings.place(_total(4))
    kind, changes = findings.compare([SERIAL, _unplaced(4, ran)], [{**SERIAL, "value": "SYNENG008"}, _unplaced(5, ran)])
    assert kind == findings.CHANGED and sorted(change["field"] for change in changes) == ["serialNumber", "total"]
    assert findings.compare([SERIAL, _unplaced(4, ran)], [SERIAL, _unplaced(5, ran)])[0] == findings.STATED_DIFFERENTLY


def test_a_record_s_name_tells_records_apart_only_inside_one_call() -> None:
    """Two apps' device lists both name a row `syn-eng-06`. They are two places, so one answer can
    state both and neither stands in for the other the next day."""
    chrome = _fact("syn-eng-06", "version", "127.0", tool="list_application_devices", app_hash="c1")
    firefox = _fact("syn-eng-06", "version", "128.0", tool="list_application_devices", call=2, app_hash="f1")
    assert findings.place(chrome) != findings.place(firefox)
    assert findings.compare([chrome, firefox], [firefox, chrome]) is None
    assert findings.compare([chrome], [firefox])[0] == findings.STATED_DIFFERENTLY


def test_the_same_answer_is_no_finding_whatever_its_order_its_calls_or_its_kinds() -> None:
    before = [SERIAL, _total(4, call=2, page_size=1, **OLD_MACS)]
    after = [_total(4, call=1, page_size=50, **OLD_MACS), {**SERIAL, "call": 2, "source": "call 2: get_device"}]
    assert findings.compare(before, after) is None
    assert findings.compare(before, before) is None
    assert findings.compare([_total(0, kind="none", **OLD_MACS)], [_total(0, **OLD_MACS)]) is None
    assert findings.compare([_total(4, **OLD_MACS)], [_total(4, kind="value", **OLD_MACS)]) is None
    assert findings.compare([_total(4, **OLD_MACS)], [_total(4.0, **OLD_MACS)]) is None  # one number


def test_a_value_that_differs_at_the_same_place_is_changed() -> None:
    kind, changes = findings.compare([SERIAL], [{**SERIAL, "value": "SYNENG008"}])
    assert kind == findings.CHANGED
    assert changes == [
        {"tool": "get_device", "record": "syn-eng-07", "field": "serialNumber", "before": "SYNENG007", "after": "SYNENG008",
         "before_read": ONE_MAC, "after_read": ONE_MAC}
    ]  # fmt: skip

    # A count that moves, cited from another call and another page size.
    kind, changes = findings.compare([_total(4, call=1, page_size=1, **OLD_MACS)], [_total(5, call=2, page_size=50, **OLD_MACS)])
    assert kind == findings.CHANGED
    assert [(change["record"], change["before"], change["after"]) for change in changes] == [("list_devices", 4, 5)]
    # Each side names its list and its page, as the trail wrote what the call ran with.
    assert [(change["before_read"], change["after_read"]) for change in changes] == [
        (_read(page_size=1, **OLD_MACS), _read(page_size=50, **OLD_MACS))
    ]

    # "None" is a count of 0 at the same place, so a none that becomes a count is a changed value.
    kind, changes = findings.compare([_total(0, kind="none", **OLD_MACS)], [_total(2, **OLD_MACS)])
    assert (kind, changes[0]["before"], changes[0]["after"]) == (findings.CHANGED, 0, 2)

    # A flag is not a number: True that became 1 is another value.
    flag = _fact("syn-eng-07", "managed", True, device_id="syn-eng-07")
    assert findings.compare([flag], [{**flag, "value": 1}])[0] == findings.CHANGED


def test_facts_that_appear_or_drop_out_are_stated_differently_and_say_which() -> None:
    other = _fact("syn-fin-01", "hostname", "syn-fin-01", tool="list_devices", **OLD_MACS)

    kind, changes = findings.compare([SERIAL], [SERIAL, other])  # a new record
    assert kind == findings.STATED_DIFFERENTLY
    assert [(change["record"], change["before"], change["after"]) for change in changes] == [("syn-fin-01", None, "syn-fin-01")]

    kind, changes = findings.compare([SERIAL, other], [SERIAL])  # a dropped record
    assert kind == findings.STATED_DIFFERENTLY
    assert [(change["record"], change["before"], change["after"]) for change in changes] == [("syn-fin-01", "syn-fin-01", None)]

    # One changed value makes the finding CHANGED, and it still lists what appeared.
    kind, changes = findings.compare([SERIAL], [{**SERIAL, "value": "SYNENG008"}, other])
    assert kind == findings.CHANGED
    assert sorted((change["record"], change["before"], change["after"]) for change in changes) == [
        ("syn-eng-07", "SYNENG007", "SYNENG008"),
        ("syn-fin-01", None, "syn-fin-01"),
    ]
    assert json.loads(json.dumps(changes)) == changes  # what the column stores is what was compared


def _days(model: str, measured: Path = _MEASURED) -> dict[str, dict[int, dict]]:
    """The baseline's kept runs of one model: question -> pass -> the run."""
    days: dict[str, dict[int, dict]] = {}
    for path in sorted(measured.glob(f"baseline.{model}.p*.jsonl")):
        for line in path.read_text().splitlines():
            row = json.loads(line)
            days.setdefault(row["question"], {})[row["pass"]] = row
    return days


def _kept_facts(row: dict) -> list[dict]:
    """A measured run's facts as an order would keep them, by the product's own function: the row's
    checked facts and its trail, which holds what each call ran with as text."""
    kept = orders.kept_facts({"facts": row["facts"]}, row["trail"])
    assert all(findings._whole(findings.place(fact)) for fact in kept), "a measured call's arguments were cut"
    return kept


def test_the_measured_runs_replayed_as_three_days_never_say_changed() -> None:
    """The baseline asked 28 questions three times of each model. Each answered run is compared with
    the next answered run of the same question, as an order would. Every pass read the same fixture
    data, so CHANGED would be a false finding, and there is none in 72 comparisons. What is stated
    differently is counted, so a change to the comparison shows up here."""
    kinds: dict[str, Counter] = {}
    differently: set[tuple[str, str]] = set()
    for model in ("27b", "35b"):
        kinds[model] = Counter()
        for question, passes in _days(model).items():
            assert sorted(passes) == [1, 2, 3], f"{model} {question} was not asked three times"
            for day, next_day in ((1, 2), (2, 3)):
                if passes[day]["outcome"] == passes[next_day]["outcome"] == orders.ANSWERED:
                    found = findings.compare(_kept_facts(passes[day]), _kept_facts(passes[next_day]))
                    kinds[model][found[0] if found else "same"] += 1
                    if found:
                        differently.add((model, question))
    assert kinds == {
        "27b": Counter({"same": 36}),
        "35b": Counter({"same": 29, findings.STATED_DIFFERENTLY: 7}),
    }
    # q03 added the list's total once and q28 stated 8, 2 and 6 facts about the same two Macs. q10 added
    # an argument to the same list, and q11 read a Mac by the id that pass's fixture gave it.
    assert differently == {("35b", "q03"), ("35b", "q10"), ("35b", "q11"), ("35b", "q28")}


def test_a_change_keeps_how_each_value_was_read_and_none_of_it_is_compared() -> None:
    """A list's own record repeats the page it was read with, and a zero can leave something out.
    Both are stored beside the value, so a reader can tell a count that moved from a shorter read."""
    unassessed = {"vulnApps.outsideCorpus": 5}
    none_found = {**_fact("syn-eng-07", "vulnApps.withFindings", 0, kind="none", device_id="syn-eng-07"), "coverage": unassessed}
    found = _fact("syn-eng-07", "vulnApps.withFindings", 2, kind="count", device_id="syn-eng-07")
    count_before = _total(4, call=1, page=1, page_size=50, **OLD_MACS)
    count_after = _total(5, call=4, page=2, page_size=25, **OLD_MACS)
    kind, changes = findings.compare([none_found, count_before], [count_after, found])
    assert kind == findings.CHANGED
    first_page, second_page = (_read(page=page, page_size=size, **OLD_MACS) for page, size in ((1, 50), (2, 25)))
    assert [tuple(change[key] for key in ("field", "before", "before_read", "after", "after_read")) for change in changes] == [
        ("vulnApps.withFindings", 0, {**ONE_MAC, "coverage": unassessed}, 2, ONE_MAC),
        ("total", 4, first_page, 5, second_page),
    ]
    assert findings.place(count_before) == findings.place(count_after)  # the place still leaves the page out

    # The same value read from another page, and a zero that leaves out something else: no finding.
    assert (
        findings.compare(
            [none_found, _total(4, page=1, **OLD_MACS)], [{**none_found, "coverage": {}}, _total(4, page=3, **OLD_MACS)]
        )
        is None
    )
    # A fact that was not stated one day has no read that day.
    [appeared] = findings.compare([SERIAL], [SERIAL, found])[1]
    assert (appeared["before"], appeared["before_read"], appeared["after_read"]) == (None, None, ONE_MAC)


def _own(field: str, value: Any, *, call: int = 1, **asked: Any) -> dict:
    """A fact at a list's own record, named by its call as the check names it."""
    return _fact(f"list_devices (call {call})", field, value, tool="list_devices", call=call, **asked)


@pytest.mark.parametrize(
    ("field", "one_day", "the_next"),
    [("page", 1, 2), ("pageSize", 50, 25), ("hasMore", True, False)],
    ids=lambda value: str(value),
)
def test_how_a_list_was_read_is_no_finding(field: str, one_day: Any, the_next: Any) -> None:
    """A page read again smaller because it did not fit, or another page asked for, moves what a
    list's own record says of its page. That is how the list was read and not a fact about the
    fleet, so it is at no place: it does not change, appear or drop out."""
    before = _own(field, one_day, page_size=50, **OLD_MACS)
    after = _own(field, the_next, call=3, page_size=25, **OLD_MACS)
    assert findings.compare([SERIAL, before], [SERIAL, after]) is None
    assert findings.compare([SERIAL, before], [SERIAL]) is None
    assert findings.compare([SERIAL], [after, SERIAL]) is None
    # Beside a real change it is not listed either.
    kind, changes = findings.compare([SERIAL, before], [{**SERIAL, "value": "SYNENG008"}, after])
    assert (kind, [change["field"] for change in changes]) == (findings.CHANGED, ["serialNumber"])
    # Only a list's own record says how it was read: the same field name on a row of it is a fact.
    row, moved = (_fact("syn-eng-07", field, value, tool="list_devices", **OLD_MACS) for value in (one_day, the_next))
    assert findings.compare([row], [moved])[0] == findings.CHANGED


# Where the tools put the page envelope of a list that is inside a record.
_ENVELOPES = (
    "pagination", "pagination.apps", "pagination.extensionAttributes", "rowsPagination", "applicationsPagination",
    "buildsPagination", "choicesPagination", "cvesPagination", "exclusions.cvesPagination",
)  # fmt: skip


@pytest.mark.parametrize("envelope", _ENVELOPES)
def test_how_a_list_inside_a_record_was_read_is_no_finding_and_its_total_is(envelope: str) -> None:
    """A Mac's record pages its apps, and an application's its builds, each with the same envelope
    under a key of its own. What that says of the page is left out like a list's own."""

    def held(name: str, value: Any) -> dict:
        return _fact("syn-eng-07", f"{envelope}.{name}", value, device_id="syn-eng-07")

    for name, one_day, the_next in (("page", 1, 2), ("pageSize", 50, 25), ("hasMore", True, False)):
        assert findings.compare([SERIAL, held(name, one_day)], [SERIAL, held(name, the_next)]) is None, name
        assert findings.compare([SERIAL], [SERIAL, held(name, the_next)]) is None, name
    kind, [change] = findings.compare([held("total", 4), held("page", 1)], [held("total", 5), held("page", 2)])
    assert (kind, change["field"], change["before"], change["after"]) == (findings.CHANGED, f"{envelope}.total", 4, 5)


def test_a_field_is_of_the_page_only_inside_an_envelope_and_the_envelopes_are_the_tools_own() -> None:
    # A record's own field that happens to end in a page field's name is a fact like any other.
    for field in ("page", "layout.page", "paginationPolicy.pageSize", "more.hasMore"):
        one_day, the_next = (_fact("syn-eng-07", field, value, device_id="syn-eng-07") for value in (1, 2))
        assert findings.compare([one_day], [the_next])[0] == findings.CHANGED, field
    # Every key the tools put an envelope under is `pagination` or ends in `Pagination`, and each is
    # tried above. A new one fails here until it is.
    source = (_APP / "mcp" / "tools.py").read_text()
    keys = set(re.findall(r'"(\w*[pP]agination)"', source))
    assert keys == {
        "pagination",
        "rowsPagination",
        "applicationsPagination",
        "buildsPagination",
        "choicesPagination",
        "cvesPagination",
    }
    assert keys == {part for envelope in _ENVELOPES for part in envelope.split(".") if part.lower().endswith("pagination")}


def test_a_list_s_total_is_still_compared_and_the_page_fields_are_the_envelope_s() -> None:
    kind, [change] = findings.compare(
        [_own("total", 4, page_size=50, **OLD_MACS)], [_own("total", 5, call=2, page_size=25, **OLD_MACS)]
    )
    assert (kind, change["field"], change["before"], change["after"]) == (findings.CHANGED, "total", 4, 5)
    # What a paged list says beside its rows, as the tools' own helper writes it: `total` counts
    # every page, and the rest is the page. A field added to the envelope fails here until it is placed.
    _, envelope = mcp_tools._page(list(range(7)), {"page": 2, "page_size": 3})
    assert set(envelope) - {"total"} == findings.PAGE_FIELDS
    assert envelope == {"page": 2, "pageSize": 3, "total": 7, "hasMore": True}


def test_a_name_two_records_share_never_says_changed() -> None:
    """The check writes a Mac by its hostname, and two Macs can share one: cited by their serial
    numbers, both are facts at one place. Which value is which Mac's is not written, so the order
    they are stated in makes no finding and a value that differs there is not called a change."""
    first, second = (_fact("macbook-pro", "osVersion", version, tool="list_devices") for version in ("15.1", "14.2"))
    assert findings.compare([first, second], [second, first]) is None
    assert findings.compare([first, second, first], [second, first]) is None  # one fact stated twice is one value

    for later in ([first, {**second, "value": "14.3"}], [first], [first, second, {**second, "value": "14.3"}]):
        kind, [change] = findings.compare([first, second], later)
        assert kind == findings.STATED_DIFFERENTLY
        assert (change["before"], change["before_read"]) == (["15.1", "14.2"], [_read(), _read()])
    assert change["after"] == ["15.1", "14.2", "14.3"]
    assert findings.compare([first], [first, second])[0] == findings.STATED_DIFFERENTLY
    # One value each day at a place is still a change, and True beside 1 is two values, not one.
    assert findings.compare([first], [second])[0] == findings.CHANGED
    flag, one = ({**first, "value": value} for value in (True, 1))
    assert (
        findings.compare([flag, one], [one, flag]) is None
        and findings.compare([flag, one], [one])[0] == findings.STATED_DIFFERENTLY
    )


def test_the_second_measurement_never_says_changed_either() -> None:
    """The same 28 questions, measured again with the check and the clock as they are now. More of
    them are answered, so more runs are compared: 90, and none says a value changed. How often the
    same data is stated differently is not held here; it is the model's, and it moves."""
    compared = 0
    for model in ("27b", "35b"):
        for question, passes in _days(model, _MEASURED_AGAIN).items():
            for day, next_day in ((1, 2), (2, 3)):
                if passes[day]["outcome"] == passes[next_day]["outcome"] == orders.ANSWERED:
                    found = findings.compare(_kept_facts(passes[day]), _kept_facts(passes[next_day]))
                    compared += 1
                    assert found is None or found[0] == findings.STATED_DIFFERENTLY, f"{model} {question} pass {day}: {found}"
    assert compared == 90


def test_every_word_a_run_can_end_with_is_an_answer_a_miss_or_neither() -> None:
    """Ruled: three runs in a row with no checked answer pause an order, and the model server's own
    stops are not among the three. A new outcome word fails here until it is put in one set."""
    assert {
        "answer_refused", "no_answer", "model_call_cap", "tool_call_cap", "token_cap", "model_refused",
        "context_window_exceeded", "reply_cut_off", "empty_reply",
    } == findings.COUNTED  # fmt: skip
    assert {"time_cap", "call_timeout", "busy", "model_error", "agent_off", runs.INTERRUPTED} <= findings.NOT_COUNTED
    assert findings.COUNTED.isdisjoint(findings.NOT_COUNTED)
    assert orders.ANSWERED not in findings.COUNTED | findings.NOT_COUNTED
    assert findings.COUNTED | findings.NOT_COUNTED | {orders.ANSWERED} == set(runs.LABELS)


def test_the_counts_are_the_ruled_ones_and_a_kind_fits_its_column() -> None:
    assert (findings.KEPT, findings.MISSES_TO_PAUSE) == (30, 3)
    assert findings.KINDS == ("changed", "stated_differently", "not_compared")
    # A finding is withheld with the word a keep is refused with for the same reason.
    assert findings.LOWERED == "permissions_lowered" and findings.LOWERED in orders.REFUSALS
    assert max(map(len, findings.KINDS)) <= AgentFinding.__table__.c.kind.type.length


def test_one_function_hands_out_a_finding_and_it_takes_the_account() -> None:
    """Ruled: a finding is read by its author alone. Row-level security knows the organization and
    not the person, so the person is held by `read`, and nothing else reads a finding's row."""
    names = re.compile(r"\bAgentFinding\b|[\"' ]agent_findings[\"' ]")
    naming = {p.relative_to(_APP).as_posix() for p in _APP.rglob("*.py") if names.search(p.read_text())}
    assert naming == {"models/schema.py", "agent/findings.py"}, f"the finding table is named in: {naming}"

    tree = ast.parse((_APP / "agent" / "findings.py").read_text())
    whole_rows = [
        (function.name, ast.unparse(call))
        for function in ast.walk(tree)
        if isinstance(function, ast.AsyncFunctionDef | ast.FunctionDef)
        for call in ast.walk(function)
        if isinstance(call, ast.Call)
        and getattr(call.func, "attr", "") == "where"
        and re.search(r"select\((.*\b)?AgentFinding(?!\.id\b)", ast.unparse(call.func))
    ]
    assert [name for name, _ in whole_rows] == ["read"], f"a second read of a finding's row: {whole_rows}"
    assert "AgentFinding.account_id == account_id" in whole_rows[0][1]
    # What it hands out of a finding read with more has room for nothing but the id, the time and the word.
    withheld = findings.Shown(id=None, created_at=None, withheld=findings.LOWERED)
    assert {name for name, value in vars(withheld).items() if value is not None} == {"withheld"}

"""Parse a single Mac's Jamf PolicyLogs locally, including on macOS Python 3.9."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

UTC = timezone.utc  # noqa: UP017 - datetime.UTC requires Python 3.11
MAX_HISTORY = 1024 * 1024
MAX_DETAILS = 65536
DETAILS = "Jamf Pro History > Policy Logs > Details"
INVALID_DETAILS = f"Check the computer ID, policy ID and unique failed run time in {DETAILS}. Supply one complete entry."
MALFORMED = "History was unreadable, inconsistent or over 1 MiB. Check the computer ID and Policy Logs in Jamf Pro."
INVALID_INPUT = "Check both positive numeric IDs and the HTTPS Jamf Pro server URL without a path."
_MEDIA = re.compile(
    r'(?:application/json|text/plain)(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*(?:utf-?8|"utf-?8"))?',
    re.IGNORECASE | re.ASCII,
)


def problem(state: str, check: str) -> dict:
    return {"state": state, "next_check": check}


def validate_media_type(media_type: str) -> None:
    if not _MEDIA.fullmatch(media_type.strip(" \t")):
        raise ValueError


def positive_id(value: object) -> int:
    # Match JamfClient's bounded ASCII decimal IDs, excluding zero.
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value):
        value = int(value)
    if type(value) is not int or not 0 < value < 10**20:
        raise ValueError
    return value


def _utc(value: str) -> datetime:
    # strptime alone allows unpadded fields. Require an explicit offset and exact precision.
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:?[0-5][0-9])", value
    ):
        raise ValueError
    fmt = "%Y-%m-%d" + value[10] + "%H:%M:%S" + (".%f" if "." in value else "") + "%z"
    return datetime.strptime(value, fmt).astimezone(UTC)


def _time(row: dict) -> str:
    times = set()
    for key in ("date_completed_epoch", "date_time_epoch"):
        if key in row:
            times.add(datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=positive_id(row[key])))
    for key in ("date_completed_utc", "date_time_utc"):
        if key in row:
            times.add(_utc(row[key]))
    if len(times) != 1:
        raise ValueError
    return _stamp(times.pop())


def _stamp(time: datetime) -> str:
    precision = "milliseconds" if time.microsecond and time.microsecond % 1000 == 0 else "auto"
    return time.isoformat(timespec=precision).replace("+00:00", "Z")


def parse_details(details: str | None, computer: int, policy: int) -> tuple[str | None, str | None]:
    if details is None:
        return None, None
    if not isinstance(details, str) or len(details) > MAX_DETAILS:
        raise ValueError
    details.encode("utf-8")
    header, text = details.split("\n", 1)
    mac, target, when = header.split()
    text = _normalized_details(text)
    if (positive_id(mac), positive_id(target)) != (computer, policy) or not text:
        raise ValueError
    return _stamp(_utc(when)), text


# Match the whole transcript. An extra action, unexplained continuation or second result
# leaves the cause unknown, even if one line on its own looks conclusive.
_SCRIPT = re.compile(
    r"(?:Executing Policy .+\n)?(?:Running script .+\n)?"
    r"Script exit code: ([0-9]{1,3})"
    r"(?:\nScript result:(?: (.+))?)?"
    r"(?:\nError running script: return code was ([0-9]{1,3})\.?)?",
    re.IGNORECASE | re.ASCII,
)
_MISSING = re.compile(
    r"(?:(?-i:[A-Z][A-Z0-9_-]{0,31}): )?"
    r"(?:required (?:test )?input(?: file)? is missing|missing required (?:input(?: file)?|parameter(?: [0-9]+)?))\.?",
    re.IGNORECASE | re.ASCII,
)


def _normalized_details(text: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def _failure(text: str, source: str) -> dict:
    result: dict = {"reason": "unknown", "next_check": DETAILS}
    if not text:
        return result
    result["source"] = source
    match = _SCRIPT.fullmatch(text)
    if not match:
        return result
    code, message, returned = match.groups()
    if not 0 < int(code) <= 255 or (returned is not None and int(returned) != int(code)):
        return result
    result.update(action="script", exit_code=int(code))
    if message and _MISSING.fullmatch(message):
        result["reason"] = "missing_required_input"
        del result["next_check"]
    return result


def _report(body: dict, computer: int, policy: int, selected: str | None, details: str | None) -> dict:
    history = body["computer_history"]
    for record in (history, history.get("general", {}), history.get("computer", {})):
        if not isinstance(record, dict):
            raise ValueError
        for key in ("id", "computer_id"):
            if key in record and positive_id(record[key]) != computer:
                raise ValueError
    logs = history["policy_logs"]
    if not isinstance(logs, list):
        raise ValueError
    runs = []
    matched = False
    invalid_details = False
    for item in logs:
        if "policy_log" in item and len(item) != 1:
            raise ValueError
        row = item.get("policy_log", item)
        if "computer_id" in row and positive_id(row["computer_id"]) != computer:
            raise ValueError
        if positive_id(row["policy_id"]) != policy:
            continue
        status = row["status"].strip().lower()
        if status not in ("pending", "completed", "failed"):
            raise ValueError
        run = {"time_utc": _time(row), "status": status}
        text = row.get("details")
        if text is not None and not isinstance(text, str):
            raise ValueError
        text = _normalized_details(text or "")
        if details is not None and run["time_utc"] == selected:
            if matched or status != "failed" or (text and text != details):
                # Validate the rest of the history before blaming the supplied Details.
                invalid_details = True
                continue
            matched = True
            run.update(_failure(details, "operator_details"))
        elif status == "failed":
            run.update(_failure(text, "policy_log"))
        runs.append(run)

    if invalid_details or (selected is not None and not matched):
        return problem("invalid_details", INVALID_DETAILS)
    report = {"computer_id": computer, "policy_id": policy, "executions": runs}
    if not runs:
        return {**report, **problem("empty", "No runs matched. Check the policy ID and this Mac's Policy Logs.")}
    return {"state": "ok", **report}


def _unique_fields(pairs: list[tuple]) -> dict:
    # A second ID, timestamp or result must never silently replace the first.
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError
    return record


def _invalid_constant(value: str) -> None:
    # Python's JSON decoder otherwise accepts NaN and infinities, even in ignored fields.
    raise ValueError


def parse_history(body: bytes, media_type: str, computer_id: int, policy_id: int, *, details: str | None = None) -> dict:
    """Return only the redacted report. Details includes the original stdin header."""
    try:
        computer, policy = positive_id(computer_id), positive_id(policy_id)
    except ValueError:
        return problem("invalid_input", INVALID_INPUT)
    try:
        selected, text = parse_details(details, computer, policy)
    except (ValueError, OverflowError):
        return problem("invalid_details", INVALID_DETAILS)
    try:
        validate_media_type(media_type)
        if len(body) > MAX_HISTORY:
            raise ValueError
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_fields, parse_constant=_invalid_constant)
        return _report(data, computer, policy, selected, text)
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        return problem("malformed", MALFORMED)

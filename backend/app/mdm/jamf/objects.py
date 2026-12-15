"""Opt-in computer profile and standalone script reads for Jamf Pro sweeps.

The two profile fields have independent baselines. Never request an entire profile,
even if safe type identifiers are missing. Standalone script text has exactly one
destination, TrackedObject.source, for the encrypted current-body store.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, TypeVar

import httpx

from app.mdm.jamf.client import JamfClient, computer_id
from app.mdm.jamf.contract import fit, storable
from app.mdm.jamf.errors import JamfResponseError, JamfSignInError, json_object
from app.mdm.jamf.privileges import PROFILE_READ, SCRIPT_READ
from app.mdm.tracked_types import CollectionResult, TrackedObject

_Heartbeat = Callable[[], Awaitable[None]]
_T = TypeVar("_T")
_INVALID = "Jamf Pro returned incomplete or inconsistent data. Check the object list and run the sweep again."
_NO_TYPES = (
    "Jamf Pro did not provide separate payload type identifiers. "
    "Check types in Jamf Pro. LoonInspect never downloads the raw profile."
)
_NO_SOURCE = "Some script bodies were unreadable. Check Read Scripts and the script details in Jamf Pro."


class _ReadError(Exception):
    """A safe diagnosis. Never pass response text, URL or script contents along."""

    def __init__(self, state: str = "failed", reason: str = _INVALID):
        super().__init__(reason)
        self.state = state
        self.reason = reason


async def _read(request: Awaitable[httpx.Response], privilege: str) -> dict:
    try:
        response = await request
        status = response.status_code
        if status == 403:
            raise _ReadError("inaccessible", f"Jamf Pro denied this read. Check the API Role for {privilege}.")
        if status == 401:
            raise _ReadError("inaccessible", "Jamf Pro rejected the renewed token. Run Test connection.")
        if status == 404:
            raise _ReadError("unavailable", "Jamf Pro could not find this resource. Check the object and Jamf Pro version.")
        if status in (405, 501):
            raise _ReadError("unsupported", "Jamf Pro does not support this read. Check the Jamf Pro version.")
        if status != 200:
            raise _ReadError("failed", f"Jamf Pro returned HTTP {status}. Check service availability and retry the sweep.")
        return json_object(response, "object")
    except JamfSignInError:
        raise _ReadError("inaccessible", "Could not sign in to Jamf Pro. Run Test connection.") from None
    except JamfResponseError:
        raise _ReadError() from None
    except httpx.HTTPError:
        raise _ReadError("failed", "Could not reach Jamf Pro. Check connectivity and retry the sweep.") from None


async def _details(
    client: JamfClient, rows: dict[str, dict], read: Callable[[str, dict], Coroutine[Any, Any, _T]], heartbeat: _Heartbeat | None
) -> list[_T]:
    """Use the same bounded waves, backoff and heartbeat as smart-group reads."""
    ids = list(rows)
    results = []
    start = 0
    while start < len(ids):
        wave = ids[start : start + client.adaptive.width]
        throttled = client.throttle.throttled_429
        results.extend(await client._wave([read(key, rows[key]) for key in wave]))
        client.adaptive.after_wave(client.throttle.throttled_429 > throttled)
        start += len(wave)
        if heartbeat:
            await heartbeat()
    return results


def _index(rows: list) -> tuple[dict[str, dict], _ReadError | None]:
    """Keep unique readable definitions. Neither occurrence of a duplicate can win."""
    indexed: dict[str, dict] = {}
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or not (key := computer_id(row.get("id"))):
            continue
        if key in seen:
            indexed.pop(key, None)
            continue
        seen.add(key)
        name = row.get("name")
        if isinstance(name, str) and storable(name).strip():
            indexed[key] = row
    return indexed, _ReadError() if len(indexed) != len(rows) else None


def _result(kind: str, discovered: int | None, items: list[TrackedObject], error: _ReadError | None) -> CollectionResult:
    if error:
        return CollectionResult(kind, "partial" if items else error.state, items, discovered, error.reason)
    return CollectionResult(kind, "complete", items, discovered)


_SCOPE_LISTS = {
    "computers": "computers",
    "computer_groups": "computerGroups",
    "buildings": "buildings",
    "departments": "departments",
    "network_segments": "networkSegments",
    "ibeacons": "iBeacons",
}


def _scope_refs(section: str, data: dict, redacted: list[str]) -> dict[str, list[str]]:
    refs: dict[str, list[str]] = {}
    for field, value in data.items():
        if field in _SCOPE_LISTS:
            if not isinstance(value, list):
                raise _ReadError()
            ids: set[str] = set()
            for member in value:
                if not isinstance(member, dict) or not (key := computer_id(member.get("id"))):
                    raise _ReadError()
                ids.add(key)
            refs[_SCOPE_LISTS[field]] = sorted(ids)
        elif value and field not in ("all_computers", "limitations", "exclusions"):
            # Unsupported and user-specific criteria are visible as a gap, never stored as personal data.
            reason = field if field in {"users", "user_groups", "jss_users", "jss_user_groups", "all_jss_users"} else "other"
            redacted.append(f"{section}.{reason}")
    return refs


def _scope_fields(detail: dict, key: str) -> dict:
    profile = detail.get("os_x_configuration_profile")
    if not isinstance(profile, dict) or computer_id(profile.get("id", key)) != key:
        raise _ReadError()
    general = profile.get("general")
    if isinstance(general, dict) and computer_id(general.get("id", key)) != key:
        raise _ReadError()
    scope = profile.get("scope")
    if (
        not isinstance(scope, dict)
        or not isinstance(scope.get("all_computers"), bool)
        or not isinstance(scope.get("limitations"), dict)
        or not isinstance(scope.get("exclusions"), dict)
        or "computer_groups" not in scope
        or "computers" not in scope
    ):
        raise _ReadError()
    redacted: list[str] = []
    return {
        "allComputers": scope["all_computers"],
        "targets": _scope_refs("targets", scope, redacted),
        "limitations": _scope_refs("limitations", scope["limitations"], redacted),
        "exclusions": _scope_refs("exclusions", scope["exclusions"], redacted),
        "redacted": sorted(set(redacted)),
    }


def _payload_types(row: dict) -> list[str] | None:
    # Only a dedicated list of identifier strings is evidence. A profile name,
    # payload count or free-form summary cannot stand in for one.
    values = row.get("payload_types", row.get("payloadTypes"))
    if isinstance(values, list) and all(
        isinstance(v, str) and len(v) <= 255 and re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", v, re.ASCII) for v in values
    ):
        return sorted(set(values))
    return None


async def collect_profiles(
    client: JamfClient,
    http: httpx.AsyncClient,
    *,
    scope: bool,
    payload_types: bool,
    between_waves: _Heartbeat | None = None,
) -> list[CollectionResult]:
    kinds = [name for name, enabled in (("profile_scope", scope), ("profile_types", payload_types)) if enabled]
    if not kinds:
        return []
    try:
        body = await _read(client.fetch_profile_list(http), PROFILE_READ.name)
        profiles = body.get("os_x_configuration_profiles")
        if not isinstance(profiles, list):
            raise _ReadError()
        indexed, error = _index(profiles)
        count = body.get("size", body.get("totalCount", len(profiles)))
        if type(count) is not int or count != len(profiles):
            error = _ReadError()
            count = None
    except _ReadError as exc:
        return [_result(kind, None, [], exc) for kind in kinds]
    if between_waves:
        await between_waves()

    results = []
    if scope:

        async def read_scope(key: str, row: dict) -> TrackedObject | _ReadError:
            try:
                detail = await _read(client.fetch_profile_scope(http, key), PROFILE_READ.name)
                return TrackedObject(key, fit(row["name"], 255), _scope_fields(detail, key))
            except _ReadError as exc:
                return exc

        scopes = await _details(client, indexed, read_scope, between_waves)
        objects = [s for s in scopes if isinstance(s, TrackedObject)]
        failure = next((s for s in scopes if isinstance(s, _ReadError)), None)
        results.append(_result("profile_scope", count, objects, error or failure))
    if payload_types:
        objects = [
            TrackedObject(key, fit(row["name"], 255), {"payloadTypes": types})
            for key, row in indexed.items()
            if (types := _payload_types(row)) is not None
        ]
        unavailable = _ReadError("unavailable", _NO_TYPES) if len(objects) < len(indexed) else None
        results.append(_result("profile_types", count, objects, error or unavailable))
    return results


def _script_fields(row: dict, source: str | None) -> dict:
    # Only metadata values with a known shape can enter observations. Notes, script
    # contents, parameter values, and shebang arguments are private.
    fields = {}
    for field in ("priority", "categoryName"):
        if isinstance(value := row.get(field), str) and value:
            fields[field] = fit(value, 255)
    if category := computer_id(row.get("categoryId")):
        fields["categoryId"] = category
    fields["parameterLabels"] = {
        str(n): fit(label, 255) for n in range(4, 12) if isinstance(label := row.get(f"parameter{n}"), str) and label
    }
    # Restrict this source-derived field to known interpreter locations. Custom
    # paths can reveal account names and arguments can contain credentials.
    if source and (
        match := re.match(
            r"^#![ \t]*(/(?:usr/|usr/local/|opt/homebrew/)?bin/(?:sh|bash|zsh|ksh|csh|tcsh|env|"
            r"python[0-9.]*|ruby|perl|osascript|swift|node|pwsh))(?=\s|$)",
            source,
        )
    ):
        fields["interpreter"] = match[1]
    return fields


async def collect_scripts(
    client: JamfClient, http: httpx.AsyncClient, *, between_waves: _Heartbeat | None = None, page_size: int = 100
) -> CollectionResult:
    """Discover the script library independently of policy references."""
    if page_size < 1:
        raise ValueError("Script page size must be positive")
    rows: list[dict] = []
    page = 0
    total = None
    discovery_error = None
    while True:
        try:
            response = await _read(client.fetch_script_page(http, page, page_size), SCRIPT_READ.name)
            count, batch = response.get("totalCount"), response.get("results")
            if type(count) is not int or count < 0 or (total is not None and total != count):
                raise _ReadError()
            total = count
            if not isinstance(batch, list) or len(batch) != min(page_size, total - len(rows)):
                raise _ReadError()
        except _ReadError as exc:
            discovery_error = exc
            break
        rows.extend(batch)
        if between_waves:
            await between_waves()
        if len(rows) == total:
            break
        page += 1
    indexed, index_error = _index(rows)

    async def read_script(key: str, row: dict) -> tuple[TrackedObject, _ReadError | None]:
        source = row.get("scriptContents")
        error = None
        if not isinstance(source, str):
            try:
                detail = await _read(client.fetch_script_detail(http, key), SCRIPT_READ.name)
                if computer_id(detail.get("id")) != key:
                    raise _ReadError()
                source = detail.get("scriptContents")
                row = {**row, **detail, "name": row["name"]}
            except _ReadError as exc:
                error = exc
        if not isinstance(source, str) or storable(source) != source:
            error = error or _ReadError("unavailable", _NO_SOURCE)
            source = None
        item = TrackedObject(key, fit(row["name"], 255), _script_fields(row, source), source)
        return item, error

    scripts = await _details(client, indexed, read_script, between_waves)
    error = discovery_error or index_error or next((error for _, error in scripts if error), None)
    return _result("script", total, [item for item, _ in scripts], error)

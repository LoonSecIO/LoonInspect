#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27"]
# ///
"""Capture one Mac's policies, scripts, history, MDM commands and DDM status from a tenant, redacted (#996, #1068).

Stage 5 of #960 was designed from Jamf's reference pages and has never been read against a tenant. This is the
trip that fixes that. The finding it feeds is `docs/spikes/jamf-policies-scripts-history.md`, which also holds the
command to run, the privileges to add to the API role first, and what this script cannot capture.

Credentials come from the environment and nowhere else — not an argument (a secret on a command line is in the
shell history and in every `ps` on the box), not a file (a file gets committed). After the token call every
request is a GET. Nothing written or printed carries the host, the tenant, a token or a learned identifier, and
a profile's raw payload is never requested: the profile path guard below refuses it before a request is built.

Redaction fails closed. Where `capture_jamf_mobile_device.py` writes an unrecognised string out as the tenant
wrote it and lists it to be read, this script replaces it: every string value is replaced unless its key is on
the vendor-vocabulary list below, and a script body, a parameter, a log line, a payload and a run-command are
replaced whatever their key is called. Keys and structure stay, so a fixture still shows the shape.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from typing import Any

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capture_jamf_mobile_device as mobile

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "fixtures", "jamf")
LEDGER = "policies_history_reads.txt"
SHAPES = "policies_history_shapes.txt"

# Where each path and privilege comes from: #996 names the history, policies, scripts, commands and DDM reads, #1068
# the profile reads; the rest is Jamf's developer reference, read 2026-12-01 (not from a tenant):
#   Classic privileges   https://developer.jamf.com/jamf-pro/docs/classic-api-minimum-required-privileges-and-endpoint-mapping
#   history subsets      https://developer.jamf.com/jamf-pro/reference/findcomputerhistorybyidsubset
#   policies             https://developer.jamf.com/jamf-pro/reference/findpoliciesbyidsubset
#   profile subsets      https://developer.jamf.com/jamf-pro/reference/findosxconfigurationprofilesbyidsubset
#   scripts              https://developer.jamf.com/jamf-pro/reference/get_v1-scripts (and /{id}, /{id}/history)
#   MDM commands         https://developer.jamf.com/jamf-pro/reference/get_v2-mdm-commands (RSQL `filter`, `;` joins)
#   DDM status items     https://developer.jamf.com/jamf-pro/reference/get_v1-ddm-clientmanagementid-status-items
#   computer inventory   https://developer.jamf.com/jamf-pro/reference/get_v1-computers-inventory (v1 and v3 are
#                        deprecated; the reference says use v4). The reference never says `general.managementId`
#                        is the `clientManagementId` the two reads above take: the run is what settles that.
HISTORY_SUBSETS = (  # computerhistory subset names, in the order the reference lists them
    "General",
    "ComputerUsageLogs",
    "Audits",
    "PolicyLogs",
    "CasperRemoteLogs",
    "ScreenSharingLogs",
    "CasperImagingLogs",
    "Commands",
    "UserLocation",
    "MacAppStoreApplications",
)
PROFILE_SCOPE_SUBSET = "Scope"  # the only profile subset ever requested; see `_guard`

# --- the profile guard -----------------------------------------------------------------
#
# A configuration profile's full record and its General subset carry the raw payload: every setting, and
# whatever secrets the tenant put in one (a Wi-Fi PSK, a certificate password). #1068 needs the scope only.
# The guard is a closed list, not a deny-list: anything under the profile resource that is not the list or the
# Scope subset is refused before a request is built, however the spelling drifts.

_PROFILE_RESOURCES = re.compile(r"/JSSResource/(osxconfigurationprofiles|mobiledeviceconfigurationprofiles)", re.I)
_PROFILE_OK = re.compile(r"/JSSResource/osxconfigurationprofiles(?:/id/\d+/subset/" + PROFILE_SCOPE_SUBSET + r")?", re.I)


def _guard(path: str) -> None:
    if not path.startswith(("/JSSResource/", "/api/")) or any(bad in path for bad in ("..", "//", "%", "?", "#")):
        raise ValueError("capture refused a path outside /JSSResource/ and /api/, or one that could climb out of them")
    if _PROFILE_RESOURCES.match(path) and not _PROFILE_OK.fullmatch(path):
        raise ValueError("capture refused a configuration-profile read that could return its raw payload")


# --- redaction ---------------------------------------------------------------------------

_ALWAYS = (  # a normalised-key substring → what replaced the value. First hit wins, and it beats the vocabulary.
    ("scriptcontent", "script body"),
    ("parameter", "parameter"),
    ("payload", "payload"),
    ("runcommand", "command"),
    ("output", "log output"),
    ("log", "log output"),
    ("message", "message"),
)
# Vendor-defined vocabulary: a key whose string values Jamf or Apple choose, never the tenant. Bare, or
# `parent.key` where the same key elsewhere is the tenant's. Small on purpose: what is missing is replaced, the run
# lists the keys it replaced by default, and adding one to this list is a one-line edit and a re-run.
_VOCABULARY = frozenset(
    [
        "frequency",
        "trigger",
        "retryevent",
        "status",
        "commandstate",
        "commandtype",
        "priority",
        "action",
        "ostype",
        "minimumnetworkconnection",
        "statusitems.key",
    ]
)
_DATE_KEY = re.compile(r"date|time|epoch|utc|expir|activation")
_DATE_VALUE = re.compile(r"\d{4}[-/]\d{2}[-/]\d{2}[0-9T:. +\-ZAPMapm]{0,30}|\d{9,14}")
_NUMERIC_ID = re.compile(r"\d{1,9}")
_SAFE_KEY = re.compile(r"[A-Za-z_][\w.\- ]{0,63}")
_NOUNS = (  # most specific first; the nearest noun up the path names the pseudonym: "Policy 3", "Script 2"
    ("group", "Group"),
    ("categor", "Category"),
    ("polic", "Policy"),
    ("script", "Script"),
    ("package", "Package"),
    ("profile", "Profile"),
    ("building", "Building"),
    ("department", "Department"),
    ("site", "Site"),
    ("segment", "Network segment"),
    ("printer", "Printer"),
    ("computer", "Computer"),
    ("user", "User"),
)


def _norm(key: str) -> str:
    return mobile._PUNCTUATION.sub("", key.lower())


class Scrub(mobile.Scrub):
    """The mobile scrub's identifier minting, behind a walk that replaces what it cannot vouch for."""

    def __init__(self) -> None:
        super().__init__()
        self.defaulted: set[str] = set()  # key paths whose strings were replaced only because nothing allowed them
        self.learned: set[str] = set()  # identifiers this run read from the Mac's own record, swept as plain text

    def mint(self, kind: str, original: Any) -> Any:
        if kind == "serial" and isinstance(original, str) and original and original not in self.seen:
            self.counts[kind] += 1
            placeholder = f"LOONMAC{self.counts[kind]:02d}"  # the mobile placeholder says LOONMOBILE, on a Mac
            self.seen[original] = self.seen[placeholder] = placeholder
        return super().mint(kind, original)

    def pseudonym(self, noun: str, original: str) -> str:
        if original not in self.seen:
            self.counts[noun] += 1
            placeholder = f"{noun} {self.counts[noun]}"
            self.seen[original] = self.seen[placeholder] = placeholder
        return self.seen[original]

    def learn(self, record: Any) -> None:
        """Remember the identifiers in a record we read but never write, so no later string can carry one."""

        def visit(value: Any, path: tuple[str, ...]) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    visit(item, (*path, str(key)))
            elif isinstance(value, list):
                for item in value:
                    visit(item, path)
            elif isinstance(value, str) and len(value) >= 6 and path:
                kind = mobile._kind(path)
                if (kind and kind != "label") or (_norm(path[-1]) == "name" and len(path) <= 2):
                    self.learned.add(value)

        visit(record, ())

    def forget(self, text: str) -> str:
        for known in sorted(self.learned, key=len, reverse=True):
            text = text.replace(known, "[learned identifier]")
        return text

    def sweep_text(self, text: str) -> str:
        text = self.forget(text)
        for pattern, kind in mobile._SWEEPS:
            if pattern.search(text):
                text = pattern.sub(lambda match, k=kind: str(self.mint(k, match.group(0))), text)
        return text

    def key(self, key: str) -> str:
        if _SAFE_KEY.fullmatch(key) and not any(p.search(key) for p, _ in mobile._SWEEPS):
            return key
        return self.pseudonym("key", key).lower().replace(" ", "_")

    def noun(self, path: tuple[str, ...]) -> str:
        for element in reversed(path[:-1]):
            normal = _norm(element)
            for needle, noun in _NOUNS:
                if needle in normal:
                    return noun
        return "Name"

    def string(self, value: str, path: tuple[str, ...]) -> str:
        if value == "":
            return value
        key = _norm(path[-1]) if path else ""
        parent = _norm(path[-2]) if len(path) > 1 else ""
        where = ".".join(path)
        for needle, label in _ALWAYS:
            if needle in key:
                self.counts[label] += 1
                return f"[{label} replaced]"
        kind = mobile._kind(path) if key != "name" else "label"
        if kind and kind != "label":
            return str(self.mint(kind, value))
        if key == "name" and any(_norm(part) == "commands" for part in path):
            return self.sweep_text(value)  # an MDM command's name is Apple's or Jamf's word, not the tenant's
        if kind == "label" or key.endswith("name"):
            return self.pseudonym(self.noun(path), value)
        if (
            key in _VOCABULARY
            or f"{parent}.{key}" in _VOCABULARY
            or (key.endswith("id") and _NUMERIC_ID.fullmatch(value))
            or (_DATE_KEY.search(key) and _DATE_VALUE.fullmatch(value))
        ):
            return self.sweep_text(value)
        self.defaulted.add(where)
        return self.pseudonym("Redacted", value)

    def walk(self, value: Any, path: tuple[str, ...] = ()) -> Any:
        if isinstance(value, dict):
            return {self.key(str(key)): self.walk(item, (*path, str(key))) for key, item in value.items()}
        if isinstance(value, list):
            return [self.walk(item, path) for item in value]
        if value is None or isinstance(value, bool) or not path:
            return value
        if isinstance(value, str):
            return self.string(value, path)
        kind = mobile._kind(path)  # a number is replaced only where a rule says it identifies someone
        return self.mint(kind, value) if kind and kind != "label" else value


def redact(payload: Any, scrub: Scrub | None = None) -> tuple[Any, Scrub]:
    scrub = scrub or Scrub()
    return scrub.walk(payload), scrub


# --- what a response looked like, measured before redaction ---------------------------------


def shape(payload: Any, scrub: Scrub) -> list[str]:
    """`path: type` for every key, a list's items under `[]`. Keys only: no value reaches a line."""
    found: dict[str, set[str]] = {}

    def visit(value: Any, path: str) -> None:
        name = {dict: "object", list: "array", str: "string", bool: "boolean", int: "integer", float: "number"}.get(
            type(value), "null"
        )
        found.setdefault(path or "(root)", set()).add(name)
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, f"{path}.{scrub.key(str(key))}" if path else scrub.key(str(key)))
        elif isinstance(value, list):
            for item in value:
                visit(item, f"{path}[]")

    visit(payload, "")
    return [f"{path}: {'|'.join(sorted(types))}" for path, types in sorted(found.items())]


def counts(payload: Any, scrub: Scrub) -> dict[str, int]:
    """How many items every list held, summed over the places it appears."""
    total: Counter[str] = Counter()

    def visit(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, f"{path}.{scrub.key(str(key))}" if path else scrub.key(str(key)))
        elif isinstance(value, list):
            total[path or "(root)"] += len(value)
            for item in value:
                visit(item, f"{path}[]")

    visit(payload, "")
    return dict(total)


def has_key(payload: Any, *needles: str) -> bool:
    """Is a key containing any needle present anywhere, even with an empty array behind it?"""
    if isinstance(payload, dict):
        return any(any(n in _norm(str(k)) for n in needles) or has_key(v, *needles) for k, v in payload.items())
    if isinstance(payload, list):
        return any(has_key(item, *needles) for item in payload)
    return False


def first_id(payload: Any) -> str | None:
    """The `id` of the first record in the first list of records, however the envelope is spelled."""
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict) and item.get("id") not in (None, ""):
                return str(item["id"])
    if isinstance(payload, dict):
        for item in payload.values():
            found = first_id(item)
            if found:
                return found
    return None


def find(payload: Any, wanted: str) -> Any:
    """The first value under a key of that (normalised) name, anywhere in a record."""
    if isinstance(payload, dict):
        for key, item in payload.items():
            if _norm(str(key)) == wanted:
                return item
        for item in payload.values():
            found = find(item, wanted)
            if found is not None:
                return found
    if isinstance(payload, list):
        for item in payload:
            found = find(item, wanted)
            if found is not None:
                return found
    return None


# --- the trip ----------------------------------------------------------------------------


class Capture:
    def __init__(self, http: httpx.Client, base: str, token: str, out_dir: str, secrets: tuple[str, ...]) -> None:
        self.http, self.base, self.token, self.out_dir = http, base, token, out_dir
        # Never to appear in anything this run writes or says: the host, the token, the client id and secret.
        self.secrets = tuple(
            sorted({s for s in (*secrets, token, base, base.split("//")[-1]) if len(s) >= 6}, key=len, reverse=True)
        )
        self.scrub = Scrub()  # one for the whole trip, so a name is one pseudonym in every file
        self.rows: list[tuple[str, str, str, str, int, str]] = []  # what, path, status, privilege, bytes, counts
        self.shapes: dict[str, list[str]] = {}
        self.notes: list[str] = []
        self.defaulted: set[str] = set()  # every key path replaced by default, across files

    def say(self, text: str) -> None:
        for secret in self.secrets:
            text = text.replace(secret, "[withheld]")
        print(self.scrub.forget(text))

    def get(
        self, what: str, template: str, privilege: str, fixture: str | None = None, params: dict | None = None, **ids: str
    ) -> Any | None:
        """One GET. The line says the template, never the filled path: a path carries the Mac's id and management id."""
        path = template.format(**ids)
        _guard(path)
        response: httpx.Response | None = None
        try:
            response = self.http.get(
                f"{self.base}{path}",
                params=params,
                headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json"},
            )
            status = str(response.status_code)
        except httpx.HTTPError as exc:  # its message carries the URL, so only its class is kept
            status = type(exc).__name__
        size, found, payload = 0, "", None
        if response is not None and response.status_code == 200:
            size = len(response.content)
            try:
                payload = response.json()
            except ValueError:
                self.notes.append(f"{what}: answered 200 but not with JSON, so nothing was written for it.")
        if payload is not None:
            found = " ".join(f"{p}×{n}" for p, n in sorted(counts(payload, self.scrub).items())[:12])
            self.shapes[what] = shape(payload, self.scrub)
            self.say(f"  {status}  GET {template}  [{privilege}]  {size} bytes  {found}".rstrip())
            if fixture:
                self.write(fixture, payload)
        else:
            self.say(f"! {status}  GET {template}  needs {privilege!r}; the run continues")
        self.rows.append((what, template, status, privilege, size, found))
        return payload

    def skip(self, what: str, template: str, privilege: str, why: str) -> None:
        self.say(f"! skipped  GET {template}  [{privilege}]  {why}")
        self.rows.append((what, template, "skipped", privilege, 0, why))

    def write(self, stem: str, payload: Any) -> None:
        """Redact, then write: nothing else writes a fixture, so no unscrubbed byte reaches disk."""
        self.scrub.defaulted = set()
        text = self.scrub.sweep_text(json.dumps(self.scrub.walk(payload), indent=2, ensure_ascii=False)) + "\n"
        self.put(f"{stem}_real.json", text)
        if self.scrub.defaulted:
            self.defaulted.update(self.scrub.defaulted)

    def put(self, name: str, text: str) -> None:
        for secret in self.secrets:
            if secret in text:  # a belt: nothing above should be able to reach here
                sys.exit(
                    f"capture stopped: {name} would have carried the host, a token or a credential. Nothing more was written."
                )
        with open(os.path.join(self.out_dir, name), "w") as handle:
            handle.write(text)
        self.say(f"  wrote {name} ({len(text.encode())} bytes)")

    def finish(self, version: str) -> None:
        """The ledger and the shapes, each merged with the previous run: a read that was 403 and now answers is a
        privilege that was *needed* — evidence the reference cannot give. No host, tenant or token in either."""
        target = os.path.join(self.out_dir, LEDGER)
        before: dict[str, str] = {}
        if os.path.exists(target):
            with open(target) as handle:
                before = {f"{r[0]}\t{r[1]}": r[2] for r in (line.rstrip("\n").split("\t") for line in handle) if len(r) > 5}
        lines = [
            f"# The reads the policies-and-history capture made (#996, #1068). Jamf Pro {version}, {datetime.now(UTC).date()}.",
            "# read <TAB> path <TAB> status <TAB> privilege <TAB> bytes <TAB> list sizes. Paths are templates.",
            "# '(needed)' marks a read that answered only once its privilege was ticked between two runs, and '(gated)'",
            "# one that stopped answering when it was unticked: the reference is a claim; that is a fact.",
        ]
        for what, path, status, privilege, size, found in self.rows:
            was = before.get(f"{what}\t{path}", "")
            mark = ""
            if status == "200" and (was.startswith("403") or "(needed)" in was):
                mark = " (needed)"
            elif status == "403" and (was.startswith("200") or "(gated)" in was):
                mark = " (gated)"
            lines.append(f"{what}\t{path}\t{status}{mark}\t{privilege}\t{size}\t{found}")
        self.put(LEDGER, "\n".join(lines) + "\n")
        shapes = os.path.join(self.out_dir, SHAPES)
        merged: dict[str, list[str]] = {}
        if os.path.exists(shapes):
            current = None
            with open(shapes) as handle:
                for line in handle.read().splitlines():
                    if line.startswith("## "):
                        current = merged.setdefault(line[3:], [])
                    elif current is not None and line:
                        current.append(line)
        merged.update(self.shapes)
        body = ["# Keys and types of every read that answered, measured before redaction. One block per read."]
        for what in sorted(merged):
            body += ["", f"## {what}", *merged[what]]
        self.put(SHAPES, "\n".join(body) + "\n")


def _settings() -> tuple[str, str, str]:
    missing = [name for name in ("JAMF_URL", "JAMF_CLIENT_ID", "JAMF_CLIENT_SECRET") if not os.environ.get(name)]
    if missing:
        sys.exit(f"capture stopped: {', '.join(missing)} not set. Export all three for an API client on the tenant.")
    return os.environ["JAMF_URL"].rstrip("/"), os.environ["JAMF_CLIENT_ID"], os.environ["JAMF_CLIENT_SECRET"]


def _token(http: httpx.Client, base: str, client_id: str, secret: str) -> str:
    data = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret}
    try:
        response = http.post(f"{base}/api/oauth/token", data=data)
    except httpx.HTTPError as exc:  # the message would carry the host
        sys.exit(
            f"capture stopped: the token call failed ({type(exc).__name__}). Check JAMF_URL and the network. Nothing was written."
        )
    if response.status_code != 200:
        sys.exit(
            f"capture stopped: Jamf refused the API client credentials ({response.status_code}). Check JAMF_URL, and "
            "the client id and secret under Settings → System → API roles and clients. Nothing was written."
        )
    return response.json()["access_token"]


def run(http: httpx.Client, base: str, token: str, out_dir: str, secrets: tuple[str, ...]) -> int:
    cap = Capture(http, base, token, out_dir, secrets)
    answer = cap.get("jamf pro version", "/api/v1/jamf-pro-version", "no privilege named")
    version = str(find(answer, "version") or "unknown") if answer else "unknown"

    # The Mac: an id from the environment, else the first one listed. Neither record is written (the inventory
    # fixtures exist); both are read for the id and the management id, and every identifier in them is learned.
    computer = os.environ.get("JAMF_COMPUTER_ID", "").strip()
    if not computer:
        listed = cap.get(
            "computer list",
            "/api/v4/computers-inventory",
            "Read Computers",
            params={"section": "GENERAL", "page": 0, "page-size": 1, "sort": "id:asc"},
        )
        computer = first_id(listed) or ""
    detail = (
        cap.get("computer detail", "/api/v4/computers-inventory-detail/{id}", "Read Computers", id=computer) if computer else None
    )
    cap.scrub.learn(detail)
    management_id = str(find(detail, "managementid") or "")
    if not computer:
        cap.notes.append(
            "No computer id: JAMF_COMPUTER_ID is unset and the list read returned no computer. The Mac-bound reads were skipped."
        )

    # 1. Computer history. Which subsets carry policy logs, and which carry commands, is read off the keys.
    if computer:
        whole = cap.get(
            "history", "/JSSResource/computerhistory/id/{id}", "Read Computers", "classic_computer_history", id=computer
        )
        carries: dict[str, set[str]] = {"policy logs": set(), "commands": set()}
        for label, needles in (("policy logs", ("policylog",)), ("commands", ("command",))):
            if whole is not None and has_key(whole, *needles):
                carries[label].add("(the whole record)")
        for name in HISTORY_SUBSETS:
            part = cap.get(
                f"history {name}",
                "/JSSResource/computerhistory/id/{id}/subset/" + name,
                "Read Computers",
                f"classic_computer_history_{name.lower()}",
                id=computer,
            )
            for label, needles in (("policy logs", ("policylog",)), ("commands", ("command",))):
                if part is not None and has_key(part, *needles):
                    carries[label].add(name)
        for label, names in carries.items():
            cap.say(f"  history subsets carrying {label}: {', '.join(sorted(names)) or 'none answered with such a key'}")

    # 2. Policies: the list, and one policy by id (JAMF_POLICY_ID, else the first listed).
    listed = cap.get("policies", "/JSSResource/policies", "Read Policies", "classic_policies")
    policy = os.environ.get("JAMF_POLICY_ID", "").strip() or (first_id(listed) or "")
    if policy:
        cap.get("policy", "/JSSResource/policies/id/{id}", "Read Policies", "classic_policy", id=policy)
    else:
        cap.skip("policy", "/JSSResource/policies/id/{id}", "Read Policies", "no policy id: the list was refused or empty")

    # 3. Scripts: does the list carry the body, or only the detail?
    scripts = cap.get(
        "scripts", "/api/v1/scripts", "Read Scripts", "scripts_list", params={"page": 0, "page-size": 100, "sort": "id:asc"}
    )
    script = first_id(scripts) or ""
    if script:
        one = cap.get("script", "/api/v1/scripts/{id}", "Read Scripts", "script_detail", id=script)
        cap.get("script history", "/api/v1/scripts/{id}/history", "Read Scripts", "script_history", id=script)
        cap.say(
            f"  script bodies: list carries scriptContents: {has_key(scripts, 'scriptcontents')}; "
            f"detail carries it: {has_key(one, 'scriptcontents')}"
        )
    else:
        cap.skip("script", "/api/v1/scripts/{id}", "Read Scripts", "no script id: the list was refused or empty")

    # 4 and 5. MDM commands for this Mac, and its declarative-management status.
    if management_id:
        cap.get(
            "mdm commands",
            "/api/v2/mdm/commands",
            "View MDM command information in Jamf Pro API",
            "mdm_commands",
            params={"filter": f"clientManagementId=={management_id}", "page": 0, "page-size": 100},
        )
        cap.get(
            "ddm status items",
            "/api/v1/ddm/{management_id}/status-items",
            "Read Computers",
            "ddm_status_items",
            management_id=management_id,
        )
    else:
        for what, template, privilege in (
            ("mdm commands", "/api/v2/mdm/commands", "View MDM command information in Jamf Pro API"),
            ("ddm status items", "/api/v1/ddm/{management_id}/status-items", "Read Computers"),
        ):
            cap.skip(what, template, privilege, "no clientManagementId: the computer detail read did not return one")

    # 6. Computer configuration profiles (#1068): the list, and one profile's scope. Never the record or General.
    profiles = cap.get(
        "profiles", "/JSSResource/osxconfigurationprofiles", "Read macOS Configuration Profiles", "classic_profiles"
    )
    profile = first_id(profiles) or ""
    if profile:
        cap.get(
            "profile scope",
            "/JSSResource/osxconfigurationprofiles/id/{id}/subset/" + PROFILE_SCOPE_SUBSET,
            "Read macOS Configuration Profiles",
            "classic_profile_scope",
            id=profile,
        )
    else:
        cap.skip(
            "profile scope",
            "/JSSResource/osxconfigurationprofiles/id/{id}/subset/Scope",
            "Read macOS Configuration Profiles",
            "no profile id",
        )
    cap.rows.append(
        ("profile payload types", "(no read requested)", "not requested", "none found without the raw payload", 0, "")
    )
    cap.say("  profile payload types: unavailable without the raw payload; nothing was requested for them")

    cap.finish(version)
    cap.say(f"redacted: {', '.join(f'{k} ×{v}' for k, v in sorted(cap.scrub.counts.items())) or 'nothing'}")
    if cap.defaulted:
        cap.say(
            f"replaced by default (not on the vendor vocabulary): {len(cap.defaulted)} keys — add one to _VOCABULARY and "
            "re-run if its value is Jamf's word, not the tenant's: " + ", ".join(sorted(cap.defaulted))
        )
    for note in cap.notes:
        cap.say(f"! {note}")
    cap.say("Read every written file before committing it: this fixtures directory is public.")
    return 0


def main(transport: httpx.BaseTransport | None = None, out_dir: str | None = None) -> int:
    base, client_id, secret = _settings()
    with httpx.Client(timeout=30, transport=transport) as http:
        token = _token(http, base, client_id, secret)
        return run(http, base, token, out_dir or FIXTURES, (client_id, secret))


if __name__ == "__main__":
    raise SystemExit(main())

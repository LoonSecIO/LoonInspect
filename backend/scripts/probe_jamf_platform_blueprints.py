"""Interactive NFR measurement for #997. Print counts and known component types only."""

import getpass
import http.client
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from urllib.parse import urlencode
from uuid import UUID

KNOWN_COMPONENTS = {
    "com.jamf.ddm-configuration-profile",
    "com.jamf.ddm.custom-declarations",
    "com.jamf.ddm-strict",
    "com.jamf.ddm.audio-accessory-settings",
    "com.jamf.ddm.disk-management",
    "com.jamf.ddm.math-settings",
    "com.jamf.ddm.passcode-settings",
    "com.jamf.ddm.safari-bookmarks",
    "com.jamf.ddm.safari-extensions",
    "com.jamf.ddm.safari-settings",
    "com.jamf.ddm.software-update-settings",
    "com.jamf.ddm.sw-updates",
    "com.jamf.ddm.app-managed",
}


def request(host, path, headers, form=None):
    conn = http.client.HTTPSConnection(host, timeout=25)
    try:
        conn.request("GET" if form is None else "POST", path, headers=headers, body=form)
        res = conn.getresponse()
        info = {"status": res.status}
        if res.status != 200:
            return info, {}
        data = res.read(2_000_001)
        if len(data) > 2_000_000:
            return {**info, "result": "response size limit reached"}, {}
        try:
            body = json.loads(data)
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            return {**info, "result": "unexpected response format"}, {}
        return info, body
    except (OSError, http.client.HTTPException):
        return {"result": "connection failed; check region, TLS and network"}, {}
    finally:
        conn.close()


KNOWN_DECLARATIONS = {
    "com.apple.configuration." + suffix
    for suffix in (
        "app.managed",
        "app.settings",
        "content-cache.settings",
        "external-intelligence.settings",
        "intelligence.settings",
        "keyboard.settings",
        "package",
        "screensharing.connection",
        "screensharing.connection.group",
        "screensharing.host.settings",
        "siri.settings",
    )
}


def declaration_types(component):
    config = component.get("configuration")
    items = config.get("declarations") if isinstance(config, dict) else None
    if not isinstance(items, list):
        return None
    result = Counter()
    for item in items:
        key = item.get("type") if isinstance(item, dict) else None
        result[key if isinstance(key, str) and key in KNOWN_DECLARATIONS else "unrecognized"] += 1
    return dict(result)


def shape(detail, group):
    scope = detail.get("scope")
    groups = scope.get("deviceGroups") if isinstance(scope, dict) else None
    steps = detail.get("steps")
    result = {
        "group_count": len(groups) if isinstance(groups, list) else None,
        "step_count": len(steps) if isinstance(steps, list) else None,
    }
    if group and isinstance(groups, list):
        result["expected_group_present"] = group in groups
    if isinstance(steps, list):
        types = Counter()
        for step in steps:
            if not isinstance(step, dict):
                continue
            components = step.get("components")
            if not isinstance(components, list):
                continue
            for component in components:
                key = component.get("identifier") if isinstance(component, dict) else None
                types[key if isinstance(key, str) and key in KNOWN_COMPONENTS else "unrecognized"] += 1
                if key == "com.jamf.ddm.custom-declarations":
                    result.setdefault("custom_declarations_by_component", []).append(declaration_types(component))
        result["component_types"] = dict(types)
        result["steps_with_predicate"] = sum(isinstance(s, dict) and bool(s.get("activationPredicate")) for s in steps)
    return result


def measure(region, environment, client_id, secret, blueprint, group, computer, udid):
    host = f"{region}.api.jamfcloud.com"
    info, auth = request(
        host,
        "/auth/token",
        {"Content-Type": "application/x-www-form-urlencoded"},
        urlencode({"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret}),
    )
    report = {"utc": datetime.now(UTC).isoformat(timespec="seconds"), "token": info}
    token = auth.get("access_token")
    if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable():
        if info.get("status") == 200:
            info["result"] = "token unavailable"
        return report
    ttl = auth.get("expires_in")
    info["ttl_seconds"] = ttl if type(ttl) is int else None
    headers = {"Authorization": "Bearer " + token, "X-Environment-Id": environment, "Accept": "application/json"}
    info, page = request(host, "/blueprints/v1/blueprints?page=0&page-size=1", headers)
    report["blueprint_list"] = info
    if info.get("status") == 200 and "result" not in info:
        rows = page.get("results")
        info["page_count"] = len(rows) if isinstance(rows, list) else None
    if blueprint:
        info, item = request(host, "/blueprints/v1/blueprints/" + blueprint, headers)
        report["blueprint_detail"] = info
        if info.get("status") == 200 and "result" not in info:
            info["expected_id_matches"] = item.get("id") == blueprint
            info.update(shape(item, group))
    if computer:
        query = urlencode({"section": "GENERAL", "page-size": 1, "filter": f"id=={computer}"})
        info, page = request(host, "/pro/v4/computers-inventory?" + query, headers)
        report["pro_inventory"] = info
        if info.get("status") == 200 and "result" not in info:
            rows = page.get("results")
            if isinstance(rows, list):
                info["page_count"] = len(rows)
                item = rows[0] if len(rows) == 1 and isinstance(rows[0], dict) else {}
                info["expected_id_matches"] = str(item.get("id")) == computer
                if udid:
                    got = item.get("udid")
                    info["expected_udid_matches"] = got.casefold() == udid.casefold() if isinstance(got, str) else None
    return report


def main():
    if not sys.stdin.isatty():
        sys.exit("Run from a local terminal so the client secret can be entered privately.")
    region = input("NFR region (us/eu/apac): ").strip().lower()
    if region not in {"us", "eu", "apac"}:
        sys.exit("Choose the region displayed in Jamf Account.")
    try:
        environment = str(UUID(input("NFR Platform environment UUID: ").strip()))
        blueprint = input("Test Blueprint UUID (Enter for list only): ").strip()
        blueprint = str(UUID(blueprint)) if blueprint else ""
        group = input("Expected platform group UUID (optional): ").strip() if blueprint else ""
        group = str(UUID(group)) if group else ""
    except ValueError:
        sys.exit("Copy the UUID from the selected NFR environment, Blueprint or group.")
    computer = input("Test Mac's numeric Pro computer ID (Enter to skip inventory): ").strip()
    if computer and not re.fullmatch(r"[1-9][0-9]{0,15}", computer):
        sys.exit("Use the test Mac's numeric Jamf Pro computer ID.")
    udid = getpass.getpass("Expected inventory UDID (optional, hidden): ").strip() if computer else ""
    client_id = input("NFR Platform client ID: ").strip()
    secret = getpass.getpass("NFR Platform client secret: ")
    if not (client_id and secret):
        sys.exit("Enter the credentials of the NFR Platform integration.")
    print(json.dumps(measure(region, environment, client_id, secret, blueprint, group, computer, udid), indent=2))


if __name__ == "__main__":
    main()

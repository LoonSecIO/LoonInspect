"""Build the offline Addigy rehearsal from the sanitized connector replies and fictional findings."""

from __future__ import annotations

from html import escape
from pathlib import Path

from app.core.content_keys import app_full_key
from app.core.vuln_library import load_epoch_if_new
from tests.addigy_fake import ORGANIZATION, FakeAddigy, fixture
from tests.test_vuln_library import _rewritten, _row
from tests.test_vuln_library_db import _pointer, _serving

SCENARIO = fixture("rehearsal")


async def load_findings(db):
    """Serve test-only verdicts through the library importer. No real app or CVE is attributed a finding."""
    rows = []
    for build in SCENARIO["builds"]:
        total = len(build["findings"])
        published = "2026-09-01T00:00:00Z" if total else None
        rows.append(
            _row(
                key_full=app_full_key(build["name"] + ".app", build["bundle"], build["version"], None),
                ids=build["findings"],
                counts={"total": total, "kev": build["kev"], "high": total, "critical": 0, "medium": 0, "low": 0},
                oldest_published={"total": published, "critical": None, "high": published, "medium": None, "low": None},
            )
        )
    bundle, signature = _rewritten(rows=rows, titles=[])
    assert await load_epoch_if_new(db, _pointer(signature=signature), transport=_serving(bundle)) is not None


def observe(fake: FakeAddigy, step: int):
    """Advance Addigy's replies only. Inventory, changes, history and assessments all go through Sync now."""
    if step == 0:
        fake.whoami["name"] = SCENARIO["tokenName"]
        fake.policies[0]["name"] = SCENARIO["policy"]
        for number in range(2, len(SCENARIO["macs"]) + 1):
            fake.add_mac(number)
        fake.add_custom_fact("studio-ring", "Rollout ring", "Pilot")
    state = SCENARIO["observations"][step]
    # Only the Air changes. Move the audit clock of every Mac, including the control machines.
    for index, (spec, mac) in enumerate(zip(SCENARIO["macs"], fake.devices, strict=True)):
        operating_system = state if index == 0 else SCENARIO["observations"][0]
        facts = {
            "device_name": spec["name"],
            "serial_number": spec["serial"],
            "device_model_name": spec["model"],
            "hardware_model": spec["hardware"],
            "os_version": operating_system["os"],
            "build_version": operating_system["build"],
            "studio-ring": "Pilot" if index == 0 else "Standard",
        }
        for key, value in facts.items():
            fake.set_fact(key, value, mac=index)
        mac["agent_audit_date"] = state["at"]
        capture = spec["capture"] if index else state["capture"]
        fake.apps[mac["agentid"]] = [
            {
                "agent_id": mac["agentid"],
                "udid": mac["facts"]["udid"]["value"],
                "orgid": ORGANIZATION,
                "last_updated": state["at"],
                "identifier": build["bundle"],
                "name": build["name"],
                "short_version": build["version"],
                "version": build["version"],
            }
            for build in SCENARIO["builds"]
            if build["name"] != "Harbor Capture" or build["version"] == capture
        ]


def write_replay(folder: Path, steps: list[tuple], export: bytes) -> Path:
    """A local, printable walkthrough of checked API responses. Only the CSV comes from the product's export."""

    def cells(tag, values):
        return "".join(f"<{tag}>{escape(str(value))}</{tag}>" for value in values)

    pages = []
    for index, (title, detail, columns, rows) in enumerate(steps, start=1):
        last = index == len(steps)
        table = "".join(f"<tr>{cells('td', row)}</tr>" for row in rows)
        link = f'<a href="#step-{index - 1}">← Back</a> ' if index > 1 else ""
        if last:
            link += '<a href="affected.csv" download>Save affected.csv</a> '
        pages.append(f"""
        <section id="step-{index}">
          <header>LoonInspect / Addigy preview · Synthetic replay · {index} of {len(steps)}</header>
          <h1>{escape(title)}</h1><p>{escape(detail)}</p>
          <table><thead><tr>{cells("th", columns)}</tr></thead><tbody>{table}</tbody></table>
          <nav>{link}<a href="#step-{1 if last else index + 1}">{"Restart" if last else "Next"} →</a></nav>
        </section>""")
    document = """<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>From inventory to action · Synthetic Addigy rehearsal</title>
    <style>
      body { margin:0; font:clamp(16px,2vw,24px)/1.5 system-ui,sans-serif; color:#123748; background:#f3f8fa }
      section { box-sizing:border-box; min-height:100vh; overflow-wrap:anywhere; padding:6vh 7vw;
                display:grid; grid-template-columns:minmax(0,1fr); align-content:center; gap:1em }
      header { font-weight:600; color:#04665e; letter-spacing:.04em; font-size:.76em }
      h1,p { margin:0; max-width:65ch }
      h1 { font-size:clamp(32px,5vw,72px); line-height:1.12; letter-spacing:-.04em }
      table { background:white; border-collapse:collapse; font-size:.85em; font-variant-numeric:tabular-nums }
      th,td { padding:.7em; text-align:left; border-bottom:1px solid #c6d8df; overflow-wrap:anywhere }
      th { background:#dbefe9 }
      a { display:inline-block; color:white; background:#055e58; border-radius:6px; padding:.5em 1em; font-size:.85em }
      @media screen { body:has(section:target) section:not(:target) { display:none } }
      @media print { section { min-height:auto; break-after:page } nav { display:none } }
    </style><body>"""
    (folder / "affected.csv").write_bytes(export)
    path = folder / "replay.html"
    path.write_text(document + "".join(pages) + "</body></html>", encoding="utf-8")
    return path

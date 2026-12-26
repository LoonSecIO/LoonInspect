"""Shaping the delivered event — the envelope half of the wire contract (#188, #189).

Splunk indexes four fields *beside* the event body: `time`, `host`, `source` and
`sourcetype`. They cost no licence volume (Splunk meters the event value, not the
envelope) and they are faster to search than a body field carrying the same string, so
by default anything that fits here is envelope-only and never duplicated into
`deviceMeta` — that is why the instance URL is `source` and not a key.

`host` is the one ruled exception (Kyle, 2026-08-31): the hostname ships in both places.
A Splunk admin can override `host` at the HEC input, and envelope fields need not
survive a summary index or an export into a case file, while the body always travels —
so the identity that joins outward to EDR, DHCP and identity logs is not left somewhere
a customer can quietly remove.

The catch is that `app.core.outbox` — the one place a HEC body is assembled — receives
only the destination and the frozen payload at delivery. No session, no Device, no run.
So the envelope's values have to be computed at *enqueue*, carried on the payload under
`ENVELOPE`, and lifted back out at delivery. The outbox removes the key whatever the
destination type, so it never reaches a customer's index or a generic webhook receiver.

`hec_event` below is the one shape a HEC event object takes on this wire — the body
wrapped, the ruled `sourcetype` beside it when the family has one, the envelope hints
beside that. Every single-event family and every fan-out sub-event (#242,
`app.core.hec_fanout`) goes through it, so the envelope cannot be applied two ways.
"""

from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import urlparse

# Reserved payload key holding the envelope hints. Popped by the outbox (`hec_events` and
# `_build_body`) before any body is sent, so it is a transport detail of the outbox and never part of the wire
# vocabulary a customer writes SPL against.
ENVELOPE = "_envelope"

# The hints `hec_event` puts on the wire. `vendor` is the one that stays inside: it picks the sourcetype's second segment
# at delivery, and is stored only where it is not Jamf's, so a Jamf event's row is byte for byte what it was.
_HEC_FIELDS = ("time", "host", "source")
_VENDOR = "vendor"

# Ports that carry no information because they are the scheme's own default.
_DEFAULT_PORTS = {"https": 443, "http": 80}


def instance_label(base_url: str) -> str:
    """The MDM instance as Splunk's `source` names it (Kyle's ruling, 2026-08-31).

    Scheme dropped, non-default port kept: `https://acme.jamfcloud.com` becomes
    `acme.jamfcloud.com`, and `https://jamf.corp.local:8443` stays
    `jamf.corp.local:8443`.

    Both halves of that earn their place. The scheme is a constant — every Jamf Pro is
    https — and dropping it makes the value typable in SPL without quoting, since `//`
    forces a quoted term where a bare host does not. The port is the opposite: it is
    identifying, because `jamf.corp.local:8443` and `:8444` are two different servers,
    and merging them would union two fleets under one name. `:` is a Splunk minor
    segmenter, so keeping it costs nothing in searchability.

    Built from `.hostname` plus an explicit port rather than `.netloc`, which would
    carry `user:pass@` through into indexed metadata if anyone ever put credentials in a
    base URL. Lowercased because hostnames are case-insensitive while Splunk's `source`
    matching is not.
    """
    parsed = urlparse(base_url if "://" in base_url else f"https://{base_url}")
    host = (parsed.hostname or base_url).strip().lower()
    try:
        port = parsed.port
    except ValueError:
        # A malformed port ("https://host:notaport") — the host alone still identifies
        # the instance, and raising here would fail a sync over a cosmetic detail.
        port = None
    if port and port != _DEFAULT_PORTS.get(parsed.scheme):
        return f"{host}:{port}"
    return host


def vendor_of(hints: Mapping[str, object] | None) -> str:
    """Which MDM an event came from, for its sourcetype."""
    vendor = (hints or {}).get(_VENDOR)
    return vendor if isinstance(vendor, str) else "jamf"


def envelope(*, occurred_at, host: str | None, source: str | None, vendor: str = "jamf") -> dict[str, object]:
    """The envelope hints for one event, dropping anything absent.

    `time` is epoch seconds, which is what HEC expects. Setting it from the event's own
    `occurred_at` is what makes Splunk's `_time` mean *when the device changed* rather
    than when the outbox worker got around to delivering it — the v0 constraint recorded
    in docs/splunk-event-shaping.md, which trails occurrence by the 30s tick and, after a
    destination outage, by up to the full retention window.

    An empty `host` is dropped rather than sent: HEC falls back to the input's own
    default for a blank one, which would collapse every affected device onto a single
    phantom host where `dc(serialNumber)` counts them all as one.

    `str | None` is a ruling, not a convenience. The run family (app.core.runs) passes
    `host=None` on purpose: a run is not about a Mac, and the candidates for filling
    that slot — the Jamf server, the worker's container — would each make `host` mean a
    second thing. Every producer calls this function; the ones with no device say so.
    """
    hints: dict[str, object | None] = {
        "time": occurred_at.timestamp() if occurred_at else None,
        "host": host or None,
        "source": source or None,
        _VENDOR: None if vendor == "jamf" else vendor,
    }
    return {key: value for key, value in hints.items() if value is not None}


def hec_event(body: Mapping[str, object], hints: Mapping[str, object], *, sourcetype: str | None) -> dict[str, object]:
    """One HEC event object: `{"event": body, ["sourcetype": …], time, host, source}`.

    HEC's JSON collector endpoint expects the event wrapped, not posted bare — without the
    wrapper "Splunk support" would silently fail to ingest. `time`, `host` and `source`
    ride beside the body as indexed metadata: they cost no licence volume and are faster
    to search than the same string in `_raw`, which is why the instance URL is envelope-only
    and never a `deviceMeta` key. `sourcetype` is Splunk's routing dimension (#81 ruling 7)
    and is decided by `app.core.wire_vocabulary`, never here: this function stamps whatever
    string it is handed and stamps nothing when handed none, so an event whose family has
    no ruled string lands under the HEC input's own default.

    `host` is the deliberate exception to envelope-only: the hostname is carried in BOTH
    places (Kyle's ruling, 2026-08-31). A Splunk admin can silently override `host` at the
    HEC input, and envelope fields may not survive a summary index or an export into a case
    file, whereas the body always travels — so the one identity that joins outward to EDR,
    DHCP and identity logs is not left somewhere a customer can quietly take away.
    """
    event: dict[str, object] = {"event": body}
    if sourcetype is not None:
        event["sourcetype"] = sourcetype
    event.update({key: hints[key] for key in _HEC_FIELDS if key in hints})
    return event

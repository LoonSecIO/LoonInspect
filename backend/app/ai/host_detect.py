"""Is this container running under Docker Desktop on a Mac? A hint with its evidence.

Verified from inside an ``alpine:3`` container on Docker Desktop 4.82.0 (2026-09-05):
``/proc/version`` carries ``linuxkit`` (Docker Desktop's VM kernel; Windows on the
WSL2 backend says ``microsoft-standard-WSL2`` instead, OrbStack says ``orbstack``, and
Colima, Podman and Docker Engine show a plain distro kernel), and ``/proc/cpuinfo``
carries ``CPU implementer : 0x61``, Apple's implementer id, which only an Apple
Silicon host produces. DMI (``/sys/class/dmi/id``) and the device tree were absent, so
nothing here reads them. Intel Macs lack the implementer signal, and ``x86_64`` plus
``linuxkit`` is then ambiguous with Windows on the Hyper-V backend: the verdict says
"Docker Desktop, host OS unknown" rather than guessing.

A hint for which card opens selected, and since #404 a gate on one card. Settings >
AI offers the "via Docker Desktop" card on a full match whose ``alias_resolves`` is true,
or (#474) where this server already holds a saved configuration for it — the AWS pod
offered a Mac-only card with no Mac anywhere near it, and the full match alone never
proved the card's default could work — and there it also opens selected. Every other
outcome says what was seen, says in one sentence why that card
is withheld, and leaves the remaining choice to the operator. Nothing here refuses
anything: a call naming ``apple_fm`` is judged, gated and logged like any other.

The native Mac app also asks here which account's program holds a loopback port
(``listening_in_this_account``); the refusal built on the answer is the adapters'.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import platform
import re
import socket
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import settings

DOCKER_DESKTOP_ALIAS = "host.docker.internal"

_APPLE_IMPLEMENTER = re.compile(r"CPU implementer\s*:\s*0x61\b")


@dataclass(frozen=True)
class HostDetection:
    # mac_app | docker_desktop | orbstack | wsl2 | unknown
    runtime: str
    # macos | unknown
    host_os: str
    apple_silicon: bool
    alias: str
    alias_resolves: bool
    evidence: dict[str, str] = field(default_factory=dict)

    @property
    def docker_desktop_on_macos(self) -> bool:
        return self.runtime == "docker_desktop" and self.host_os == "macos"


def _runtime_from(proc_version: str) -> str:
    text = proc_version.lower()
    if "linuxkit" in text:
        return "docker_desktop"
    if "orbstack" in text:
        return "orbstack"
    if "microsoft" in text:
        return "wsl2"
    return "unknown"


def detect(
    proc_version: str,
    cpuinfo: str,
    *,
    alias_resolves: bool,
    alias: str = DOCKER_DESKTOP_ALIAS,
) -> HostDetection:
    """The pure function: strings in, verdict and evidence out. Table-tested."""
    runtime = _runtime_from(proc_version)
    apple_silicon = bool(_APPLE_IMPLEMENTER.search(cpuinfo))
    # A VM runtime on Apple Silicon is a Mac. Apple Silicon under no recognised VM
    # (Asahi, or a runtime this table does not know) stays "unknown" on purpose.
    host_os = "macos" if apple_silicon and runtime in {"docker_desktop", "orbstack"} else "unknown"
    kernel = proc_version.split("(", 1)[0].removeprefix("Linux version ").strip()
    implementer = _APPLE_IMPLEMENTER.search(cpuinfo)
    return HostDetection(
        runtime=runtime,
        host_os=host_os,
        apple_silicon=apple_silicon,
        alias=alias,
        alias_resolves=alias_resolves,
        evidence={
            "kernel": kernel or "(unreadable)",
            "cpuImplementer": implementer.group(0).split(":", 1)[1].strip() if implementer else "(absent)",
            "alias": f"{alias} {'resolves' if alias_resolves else 'does not resolve'}",
        },
    )


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _resolves(alias: str) -> bool:
    try:
        socket.getaddrinfo(alias, None, type=socket.SOCK_STREAM)
        return True
    except (OSError, UnicodeError):
        return False


def is_native_mac_app() -> bool:
    return settings.instance_kind == "mac-app" and platform.system() == "Darwin" and platform.machine() == "arm64"


# --- whose program is listening (the Mac app) ---------------------------------------------------
#
# Every user account on a Mac shares its loopback addresses, so 127.0.0.1:1976 is whichever
# account's program bound the port first: the operator's `fm serve`, or, once that has quit,
# anything another account started there. The Mac app asks before an AI call to a loopback
# address (``app.ai.adapters._proven_listener``). In a container, loopback is the container's own.
#
# lsof with ``-u`` lists only sockets held by this account's processes. Verified on macOS 27.3
# (lsof 4.91), 2026-12-09, against listeners a Python process opened on free loopback ports:
# 127.0.0.1, 0.0.0.0, ::1, a dual-stack :: and a v6-only :: each came back as one line under the
# process (``n127.0.0.1:P``, ``n*:P`` under ``tIPv4``; ``n[::1]:P``, ``n*:P`` under ``tIPv6`` for
# both kinds of ::); a free port, and a port bound but not listening, came back empty with exit
# status 1; a bad argument exits 1 with words on stderr. Each run took about 55 ms. A listener in
# another account cannot be shown here (this Mac has one account), so that case is still owed.

LSOF = "/usr/sbin/lsof"
# One fork per port for a burst of calls (a sweep's summaries, a page of Explain clicks), short
# enough that a server that has just quit is not believed for long.
LISTENER_CACHE_SECONDS = 2.0
_LSOF_TIMEOUT_SECONDS = 5.0
_listeners: dict[int, tuple[float, tuple[tuple[str, str], ...] | None]] = {}


def _own_listeners(port: int) -> tuple[tuple[str, str], ...] | None:
    """``(family, address)`` of every TCP socket listening on ``port`` in this account's
    processes, as lsof prints them (``IPv4``/``IPv6``; an address, or ``*`` for any), or None
    when lsof could not say."""
    command = [LSOF, "-w", "-nP", "-a", f"-iTCP:{port}", "-sTCP:LISTEN", "-u", str(os.getuid()), "-F", "tn"]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=_LSOF_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    # Exit status 1 is both "none found" and an error; only an error writes to stderr (-w).
    if done.returncode not in (0, 1) or (done.returncode == 1 and done.stderr.strip()):
        return None
    found: list[tuple[str, str]] = []
    family = None
    for line in done.stdout.splitlines():
        if line.startswith("f"):
            family = None
        elif line.startswith("t"):
            family = line[1:]
        elif line.startswith("n") and family in ("IPv4", "IPv6"):
            address, _, bound_port = line[1:].rpartition(":")
            if bound_port == str(port):
                found.append((family, address.strip("[]")))
    return tuple(found)


def _plain(address: ipaddress.IPv4Address | ipaddress.IPv6Address):
    return getattr(address, "ipv4_mapped", None) or address


def _answers(dialled: ipaddress.IPv4Address | ipaddress.IPv6Address, family: str, bound: str) -> bool:
    """Whether a socket listening at ``bound`` takes a connection to ``dialled``."""
    if bound == "*":
        # An IPv6 wildcard also takes IPv4 unless it was opened v6-only, which lsof does not
        # show. A card at 127.0.0.1 never reached such a socket, so it never worked against it.
        return family == "IPv6" or dialled.version == 4
    try:
        return _plain(ipaddress.ip_address(bound)) == dialled
    except ValueError:
        return False


async def listening_in_this_account(address: str, port: int) -> bool | None:
    """Whether a program of this macOS account is listening where a connection to
    ``address:port`` lands: True, False, or None when lsof could not say. Cached per port for
    ``LISTENER_CACHE_SECONDS``."""
    now = time.monotonic()
    cached = _listeners.get(port)
    if cached is None or cached[0] <= now:
        cached = (now + LISTENER_CACHE_SECONDS, await asyncio.to_thread(_own_listeners, port))
        _listeners[port] = cached
    entries = cached[1]
    if entries is None:
        return None
    dialled = _plain(ipaddress.ip_address(address))
    return any(_answers(dialled, family, bound) for family, bound in entries)


async def read_host_detection(
    *,
    proc_version_path: str = "/proc/version",
    cpuinfo_path: str = "/proc/cpuinfo",
    resolve: Callable[[str], bool] = _resolves,
) -> HostDetection:
    """The packaged Apple silicon app reaches its Mac directly. Containers use the Linux and DNS probes."""
    if is_native_mac_app():
        return HostDetection(
            runtime="mac_app",
            host_os="macos",
            apple_silicon=True,
            alias="",
            alias_resolves=False,
            evidence={"platform": f"macOS {platform.mac_ver()[0]} (arm64)"},
        )
    alias_resolves = await asyncio.to_thread(resolve, DOCKER_DESKTOP_ALIAS)
    return detect(_read(proc_version_path), _read(cpuinfo_path), alias_resolves=alias_resolves)


def apple_system_window(base_url: str, setup_endpoint: str, setup_version: str) -> int | None:
    """Read the native inference Mac, or the operator's version for this exact fm serve endpoint."""
    native = {"http://127.0.0.1:1976/v1", "http://[::1]:1976/v1", "http://localhost:1976/v1"}
    if platform.system() == "Darwin" and base_url in native:
        version = platform.mac_ver()[0]
    elif base_url == setup_endpoint.rstrip("/"):
        version = setup_version
    else:
        return None
    if re.fullmatch(r"27\.3(?:\.[0-9]+)?", version):
        return 8192
    return 4096 if re.fullmatch(r"26(?:\.[0-9]+){0,2}", version) else None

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
"""

from __future__ import annotations

import asyncio
import platform
import re
import socket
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

"""Exercise the CLI with disposable instances, even while the real app is running."""

import json
import os
import plistlib
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
SOCKET = MAC / "shell/Sources/LoonInspect/InventorySocket.swift"


def run(root):
    contents = root / "Applications/LoonInspect.app/Contents"
    binary = root / "Library/LoonInspect/bin/looninspectctl"
    contents.mkdir(parents=True)
    binary.parent.mkdir(parents=True)
    info = {"CFBundleIdentifier": "io.loonsec.looninspect", "CFBundleExecutable": "LoonInspect", "CFBundleShortVersionString": "1.7.0", "CFBundleVersion": "10700.1.2"}
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    # This runner never lists another test's fixtures or connects to a real app.
    name = f"TestLI{os.getpid()}"
    stub = root / name
    compile_swift = ["swiftc", "-module-cache-path", str(root / "cache"), str(SOCKET)]
    cli = (MAC / "shell/cli/main.swift").read_text()
    assert cli.count('"LoonInspect".utf8') == 1
    main = root / "main.swift"
    cli = cli.replace('"/Applications/LoonInspect.app"', json.dumps(str(contents.parent)))
    main.write_text(cli.replace('"LoonInspect".utf8', f'"{name}".utf8'))
    subprocess.run([*compile_swift, str(main), "-o", str(binary)], check=True)
    main.write_text("""
import Foundation
let classes = Array(CommandLine.arguments.dropFirst())
let listener = InventorySocket.serve {
    if classes == ["stall"] { sleep(5) }
    return .reply(for: classes)
}
guard listener != nil else { exit(1) }
print("ready")
fflush(stdout)
_ = readLine()
unlink(InventorySocket.path(getpid()))
""")
    subprocess.run([*compile_swift, str(main), "-o", str(stub)], check=True)

    @contextmanager
    def app(*classes):
        with subprocess.Popen([stub, *classes], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
            try:
                assert p.stdout.readline().strip() == "ready"
                yield
            finally:
                p.communicate("\n", timeout=4)

    def check(args, expected, status=0):
        result = subprocess.run([binary, *args.split()], capture_output=True, text=True, timeout=4)
        assert (result.stdout, result.returncode) == (expected + "\n", status), (args, result)
        assert not result.stderr, result.stderr

    def query(key, value, status=0):
        check(key, value, status)
        check(f"{key} --ea", f"<result>{value}</result>")
        check(f"--ea {key}", f"<result>{value}</result>")
        typed = {"true": True, "false": False}.get(value, value)
        if value == "unknown" and key != "busy":
            typed = None
        expected = json.dumps({key: typed}, separators=(",", ":"))
        check(f"{key} --json", expected, status)
        check(f"--json {key}", expected, status)

    check("--version", "looninspectctl 0.1.0")
    help_text = subprocess.run([binary, "--help"], capture_output=True, text=True, check=True)
    assert help_text.stdout.startswith("Usage:") and not help_text.stderr
    for flag in ("--ea", "--json", "busy", "version", "build", "device-sweep", "catalog-refresh"):
        assert flag in help_text.stdout
    for invalid in ("", "--ea", "--ea invalid", "--prepare-update", "--busy", "--busy --ea",
                    "--version --ea", "--json --version", "--ea busy --json", "busy --ea --ea",
                    "busy --json --json", "busy running", "busy --bad", "busy extra", "busy busy"):
        result = subprocess.run([binary, *invalid.split()], capture_output=True)
        assert result.returncode == 64 and not result.stdout and result.stderr.startswith(b"Usage:"), invalid
    template = (MAC / "mgmt/jamf-ea.sh").read_text()
    assert "/Applications/" not in template
    ea = root / "ea.sh"
    ea.write_text(template.replace("/Library/LoonInspect/bin/looninspectctl", str(binary)))
    assert subprocess.check_output(["/bin/sh", ea], text=True) == "<result>stopped</result>\n"
    binary.rename(root / "saved-cli")
    assert subprocess.check_output(["/bin/sh", ea], text=True) == "<result>unavailable</result>\n"
    (root / "saved-cli").rename(binary)
    query("version", "1.7.0")
    query("build", "10700.1.2")
    (contents / "Info.plist").unlink()
    query("version", "unknown", 3)
    query("build", "unknown", 3)
    query("busy", "stopped", 2)
    query("running", "false")
    query("device-sweep", "false")
    with app():
        query("busy", "idle")
        query("running", "true")
        with app("catalog"):
            query("busy", "busy", 1)
            query("device-sweep", "false")
            query("catalog-refresh", "true")
        with app("incompatible"):
            query("busy", "unknown", 3)
            query("device-sweep", "unknown", 3)
            with app("device_sweep", "catalog"):
                query("busy", "busy", 1)
                query("device-sweep", "true")
    with app("stall"), app("stall"):
        started = time.monotonic()
        check("busy", "unknown", 3)
        assert time.monotonic() - started < 3
    check("busy", "stopped", 2)
    print("PASS: queries, CLI version, help, Jamf XML, JSON, invalid flags, sessions, timeout and quit")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        run(Path(scratch))

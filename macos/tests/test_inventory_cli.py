"""Exercise the CLI with disposable instances, even while the real app is running."""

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
    contents = root / "LoonInspect.app/Contents"
    binary = contents / "MacOS/looninspectctl"
    binary.parent.mkdir(parents=True)
    info = {"CFBundleExecutable": "LoonInspect", "CFBundleShortVersionString": "1.7.0", "CFBundleVersion": "10700.1.2"}
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    # This runner never lists another test's fixtures or connects to a real app.
    name = f"TestLI{os.getpid()}"
    stub = root / name
    compile_swift = ["swiftc", "-module-cache-path", str(root / "cache"), str(SOCKET)]
    cli = (MAC / "shell/cli/main.swift").read_text()
    assert cli.count('"LoonInspect".utf8') == 1
    main = root / "main.swift"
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

    check("--version", "1.7.0 (10700.1.2)")
    check("--ea version", "<result>1.7.0</result>")
    check("--ea build", "<result>10700.1.2</result>")
    check("--busy", "stopped", 2)
    check("--ea running", "<result>false</result>")
    for invalid in ("--ea", "--ea invalid", "--prepare-update", "--busy extra"):
        result = subprocess.run([binary, *invalid.split()], capture_output=True)
        assert result.returncode == 64 and not result.stdout and result.stderr.startswith(b"Usage:")
    with app():
        check("--busy", "idle")
        check("--ea running", "<result>true</result>")
        check("--ea busy", "<result>idle</result>")
        with app("catalog"):
            check("--busy", "busy", 1)
            check("--ea busy", "<result>busy</result>")
            check("--ea device-sweep", "<result>false</result>")
            check("--ea catalog-refresh", "<result>true</result>")
        with app("incompatible"):
            check("--busy", "unknown", 3)
            check("--ea busy", "<result>unknown</result>")
            with app("device_sweep", "catalog"):
                check("--busy", "busy", 1)
                check("--ea device-sweep", "<result>true</result>")
    with app("stall"), app("stall"):
        started = time.monotonic()
        check("--busy", "unknown", 3)
        assert time.monotonic() - started < 3
    check("--busy", "stopped", 2)
    print("PASS: version, build, Jamf XML, invalid flags, overlapping sessions, inconclusive status, deadline and quit")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        run(Path(scratch))

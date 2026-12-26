"""Run the actual mgmt decisions on a private volume fixture. Never invoke the system installer."""
import os
import plistlib
import subprocess
import tempfile
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
FIXTURE = r'''
import Darwin
import Foundation
let volume = FileManager.default.currentDirectoryPath
let owner = getuid()
let systemMajor = FileManager.default.fileExists(atPath: "unsupported") ? 25 : 26
func lastWake() -> TimeInterval? { 0 }
func run(_ path: String, _ args: [String]) throws -> Data {
    let fm = FileManager.default
    let receipt = URL(fileURLWithPath: volume + "/receipt")
    switch (path, args.first) {
    case ("/usr/sbin/pkgutil", "--pkgs"):
        return Data((fm.fileExists(atPath: receipt.path) ? package : "another.package").utf8)
    case ("/usr/sbin/pkgutil", "--pkg-info-plist"):
        return try Data(contentsOf: receipt)
    case ("/usr/sbin/pkgutil", "--forget"):
        guard args == ["--forget", package], !fm.fileExists(atPath: "fail-forget") else { throw Failure("receipt") }
        try fm.removeItem(at: receipt)
        return Data()
    case ("/usr/bin/codesign", "--verify"):
        guard args.contains("--strict"), !fm.fileExists(atPath: "wrong-signature") else { throw Failure("signature") }
        return Data()
    case ("/bin/ps", "-axww"):
        return try Data(contentsOf: URL(fileURLWithPath: volume + "/processes"))
    default: fatalError("Unexpected tool")
    }
}
'''


def exercise(root):
    root = root.resolve()
    source = MAC / "mgmt/main.swift"
    config = root / "Build.swift"
    config.write_text('let signingTeam = "TEST"\nlet packageBuild = "10601.10.1"\n')
    platform = root / "Fixture.swift"
    platform.write_text(FIXTURE)
    tool = root / "tool"
    compile_cmd = ["swiftc", "-module-cache-path", root / "cache", source, config]
    subprocess.run([*compile_cmd, MAC / "mgmt/Platform.swift", "-o", tool], check=True)
    assert subprocess.run([tool, "--help"], capture_output=True).returncode == 0
    assert subprocess.run([tool, "begin"], capture_output=True).returncode == 64
    if os.geteuid() != 0:
        assert subprocess.run([tool, "prepare-update"], capture_output=True).returncode == 77
    subprocess.run([*compile_cmd, "-D", "PACKAGE_SCRIPT", platform, "-o", tool], check=True)
    app = root / "Applications/LoonInspect.app"
    library = root / "Library/LoonInspect"
    binary = library / "bin"
    receipt = root / "receipt"
    processes = root / "processes"
    gate = root / "private/var/run/io.loonsec.looninspect.maintenance"
    gate.parent.mkdir(parents=True)
    library.parent.mkdir(mode=0o755)
    data = root / "Users/test/Library/Application Support/LoonInspect/pgdata"
    data.mkdir(parents=True)
    personal = root / "Users/test/Applications/LoonInspect.app"
    personal.mkdir(parents=True)
    processes.write_text("/sbin/launchd\n")

    def check(action, code=0, output=""):
        result = subprocess.run([tool, *action.split()], cwd=root, text=True, capture_output=True, timeout=10)
        assert result.returncode == code and output in result.stdout, (action, result)
        if code not in (0, 3):
            assert result.stderr.strip(), action

    def install(version):
        (app / "Contents").mkdir(parents=True, exist_ok=True)
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleVersion": version}))
        binary.mkdir(parents=True, exist_ok=True)
        for name in ("looninspect-mgmt", "looninspectctl"):
            (binary / name).write_text("fixture")
        receipt.write_bytes(plistlib.dumps({"pkg-version": version}))

    check("status", 3, "absent")
    check("uninstall --force", 64)
    (root / "unsupported").touch()
    check("begin", 69)
    assert not gate.exists()
    (root / "unsupported").unlink()
    check("begin")
    check("begin", 75)
    check("prepare-update", 75)
    install("10601.10.1")
    check("finish")
    assert not gate.exists()
    check("verify", 0, "installed 10601.10.1")
    check("prepare-update", 0, "ready")
    for process in ("LoonInspect", "/Applications/LoonInspect.app/Contents/Resources/postgres/bin/postgres",
                    "/Users/other/LoonInspect.app/Contents/Resources/python/bin/python3", ""):
        processes.write_text(process)
        check("begin", 75)
        check("uninstall", 75)
        assert app.exists() and receipt.exists() and not gate.exists()
    processes.write_text("/sbin/launchd\n")
    install("10601.11.1")
    check("begin", 65)
    install("10601.9.1")
    check("begin")
    install("10601.10.1")
    check("finish")
    (root / "wrong-signature").touch()
    check("uninstall", 65)
    (root / "wrong-signature").unlink()
    binary.chmod(0o777)
    check("verify", 65)
    binary.chmod(0o755)
    (binary / "looninspectctl").unlink()
    (binary / "looninspectctl").symlink_to(data)
    check("uninstall", 65)
    (binary / "looninspectctl").unlink()
    check("verify", 65)
    install("10601.10.1")
    unrelated = library / "other"
    unrelated.touch()
    check("uninstall --dry-run", 0, "Would forget")
    assert app.exists() and not gate.exists()
    (root / "fail-forget").touch()
    check("uninstall", 65)
    assert receipt.exists() and (binary / "looninspect-mgmt").exists()
    (root / "fail-forget").unlink()
    check("uninstall", 0, "removed")
    check("uninstall", 0, "absent")
    assert not any(p.exists() for p in (app, receipt, binary, gate))
    app.mkdir()
    check("uninstall", 65)
    check("begin", 65)
    assert app.exists() and personal.exists() and data.exists() and unrelated.exists()
    print("PASS: managed install, upgrade, deferral, ownership, preview, retry, removal and data retention")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        exercise(Path(scratch))

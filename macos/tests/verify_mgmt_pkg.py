"""Check a built managed PKG without installing it or touching the receipt database."""
import plistlib
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def require(condition, problem):
    if not condition:
        raise SystemExit(f"Managed package verification failed. {problem} Check build-mgmt-pkg.sh and rebuild.")


def verify(pkg, team, version):
    with tempfile.TemporaryDirectory() as work:
        expanded = Path(work) / "expanded"
        subprocess.run(["pkgutil", "--expand-full", pkg, expanded], check=True)
        info = ET.parse(expanded / "PackageInfo").getroot()
        for name, value in (("identifier", "io.loonsec.looninspect.managed"), ("version", version),
                            ("install-location", "/"), ("relocatable", "false")):
            require(info.get(name) == value, f"Wrong {name}.")
        payload = expanded / "Payload"
        app = payload / "Applications/LoonInspect.app"
        require(plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleVersion"] == version,
                "Receipt and app builds differ.")
        bom = subprocess.check_output(["lsbom", expanded / "Bom"], text=True)
        entries = {row[0]: row[1:3] for row in (line.split("\t") for line in bom.splitlines())}
        for path in ("Applications/LoonInspect.app", "Library/LoonInspect", "Library/LoonInspect/bin",
                     "Library/LoonInspect/bin/looninspectctl", "Library/LoonInspect/bin/looninspect-mgmt"):
            expected = "100755" if "/bin/" in path else "40755"
            require(entries.get("./" + path) == [expected, "0/0"], f"Expected root:wheel and mode 755 at {path}.")
        tools = payload / "Library/LoonInspect/bin"
        for file, suffix in ((app, ""), (tools / "looninspectctl", ".ctl"), (tools / "looninspect-mgmt", ".mgmt"),
                             (expanded / "Scripts/check", ".pkgcheck")):
            rule = (f'=anchor apple generic and identifier "io.loonsec.looninspect{suffix}" '
                    f'and certificate leaf[subject.OU] = "{team}" '
                    'and certificate leaf[field.1.2.840.113635.100.6.1.13] exists')
            subprocess.run(["codesign", "--verify", "--strict", "--deep", "-R", rule, file], check=True)
        for step in ("preinstall", "postinstall"):
            require(info.find(f"scripts/{step}") is not None, f"No {step} registered.")
            subprocess.run(["/bin/sh", "-n", expanded / "Scripts" / step], check=True)
        print("PASS: managed package paths, ownership, receipt, scripts, app and helper signatures")


if __name__ == "__main__":
    verify(*sys.argv[1:])

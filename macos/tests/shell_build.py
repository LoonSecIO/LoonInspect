"""How the app's own shell is compiled, for the tests that compile its sources (#1165).

swiftc alone uses the Swift 5 language mode and whichever Xcode is selected. The app is built in the mode
macos/shell/Package.swift names, by the Xcode the release workflow selects, and both change what a source
means: in the Swift 6 mode a delegate method that nearly matches its protocol is never called, and a closure
taken for the main actor's ends the process when another thread runs it.
"""

import os
import re
from pathlib import Path

MACOS = Path(__file__).resolve().parents[1]


def language_mode():
    """The -swift-version of the shell's package."""
    modes = re.findall(r"^\s*swiftLanguageModes: \[\.v(\d)\]", (MACOS / "shell/Package.swift").read_text(), re.M)
    assert len(modes) == 1, "macos/shell/Package.swift no longer names one language mode as swiftLanguageModes: [.vN]"
    return modes[0]


def environment():
    """This environment, with the release's Xcode where this machine has it. The hosted runner's default is older."""
    workflow = MACOS.parent / ".github/workflows/macos-release.yml"
    selected = set(re.findall(r"xcode-select -s (/\S+/Contents/Developer)", workflow.read_text()))
    assert len(selected) == 1, f"macos-release.yml selects {sorted(selected)}, and a release is built with one Xcode"
    developer = selected.pop()
    return {**os.environ, "DEVELOPER_DIR": developer} if os.path.isdir(developer) else dict(os.environ)

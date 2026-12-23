#!/usr/bin/env python3
"""The web app the Mac app carries: how web-build.sh makes and checks one, and which job of the release workflow
makes it. No network and no real npm: the build here is a stand-in that writes a page."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

MACOS = Path(__file__).resolve().parents[1]
SCRIPT = MACOS / "scripts/web-build.sh"
WORKFLOW = MACOS.parent / ".github/workflows/macos-release.yml"
COMMIT, OTHER = "a" * 40, "b" * 40
NODE = """#!/bin/sh
case "$1" in --version) echo v22.1.0 ;; -p) echo 22 ;; esac
"""
NPM = """#!/bin/sh
echo "npm $1" >>"$CALLS"
[ "$1" != "$FAILS" ] || { echo "why it failed"; exit 1; }
[ "$1" != run ] || { mkdir -p dist/assets; echo "<html>" >dist/index.html; echo 1 >dist/assets/app.js; }
"""


class WebBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        self.room = Path(room.name)
        self.out, self.source, tools = self.room / "web", self.room / "frontend", self.room / "bin"
        self.source.mkdir()
        (self.source / "package-lock.json").write_text("{}")
        tools.mkdir()
        for name, text in (("node", NODE), ("npm", NPM)):
            (tools / name).write_text(text)
            (tools / name).chmod(0o755)
        self.env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "CALLS": str(self.room / "calls"), "FAILS": ""}

    def ran(self, *arguments: object, **env: str) -> subprocess.CompletedProcess[str]:
        words = ["bash", str(SCRIPT), *map(str, arguments)]
        return subprocess.run(words, check=False, capture_output=True, text=True, timeout=30, env={**self.env, **env})

    def made(self) -> None:
        done = self.ran("make", self.source, self.out, COMMIT)
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def refused(self, sentence: str, *arguments: object, **env: str) -> str:
        done = self.ran(*arguments, **env)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn(sentence, done.stderr)
        return done.stderr

    def test_it_installs_builds_and_says_what_made_it(self) -> None:
        (self.source / "dist").mkdir()
        (self.source / "dist/old.js").write_text("left from another build")
        self.out.mkdir()
        (self.out / "old.js").write_text("left from another build")
        self.made()
        self.assertEqual((self.room / "calls").read_text().split("\n")[:2], ["npm ci", "npm run"])
        self.assertEqual((self.out / "built.txt").read_text(), f"commit {COMMIT}\nnode v22.1.0\n")
        files = sorted(str(path.relative_to(self.out)) for path in self.out.rglob("*") if path.is_file())
        self.assertEqual(files, ["built.txt", "dist/assets/app.js", "dist/index.html"])
        self.assertEqual(self.ran("check", self.out, COMMIT).returncode, 0)

    def test_a_failed_install_or_build_stops_it_with_the_last_lines(self) -> None:
        for step in ("ci", "run"):
            said = self.refused("the frontend build failed", "make", self.source, self.out, COMMIT, FAILS=step)
            self.assertIn("why it failed", said)
            self.assertFalse((self.out / "built.txt").exists())

    def test_a_web_app_of_another_commit_or_not_whole_is_refused(self) -> None:
        self.made()
        self.refused(f"was made from '{COMMIT}', and this app is built from {OTHER}", "check", self.out, OTHER)
        self.refused("holds no finished web app", "check", self.room / "nowhere", COMMIT)
        stamp = self.out / "built.txt"
        for text, sentence in (
            (f"commit {COMMIT}\n", "which node made it"),
            (f'commit {COMMIT}\nnode v22", "x\n', "which node made it"),
            ("", "was made from ''"),
        ):
            stamp.write_text(text)
            self.refused(sentence, "check", self.out, COMMIT)
        (self.out / "dist/index.html").write_text("")
        self.refused("holds no finished web app", "check", self.out, COMMIT)

    def test_a_web_app_that_holds_anything_but_web_files_is_refused(self) -> None:
        self.made()
        link = self.out / "dist/assets/link.js"
        link.symlink_to("/etc/hosts")
        self.refused("neither a file nor a folder: dist/assets/link.js", "check", self.out, COMMIT)
        link.unlink()
        # Neither its name nor its mode says what it is: the artifact between the two jobs keeps no mode.
        code = self.out / "dist/assets/app 2.js"
        code.write_bytes(Path("/bin/ls").read_bytes())
        code.chmod(0o644)
        self.refused("holds an executable: dist/assets/app 2.js", "check", self.out, COMMIT)

    def test_what_it_is_not_asked_right(self) -> None:
        for arguments in ((), ("make", self.source, self.out), ("check", self.out), ("sell", self.out, COMMIT)):
            self.refused("usage: web-build.sh", *arguments)
        self.refused("is not a full commit id", "make", self.source, self.out, "main")
        self.refused("has no package-lock.json", "make", self.room, self.out, COMMIT)


def jobs() -> dict[str, str]:
    """Each job of the release workflow, by its key, without its comments."""
    text = WORKFLOW.read_text().split("\njobs:\n", 1)[1]
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    parts = re.split(r"^  ([a-z][a-z-]*):$", text, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


class ReleaseWorkflowTests(unittest.TestCase):
    def test_the_first_job_makes_the_web_app_and_is_given_nothing(self) -> None:
        web = jobs()["web"]
        self.assertIn('web-build.sh make frontend "$RUNNER_TEMP/web" "$(git rev-parse HEAD)"', web)
        for given in ("secrets.", "environment:", "permissions:", "github.token"):
            self.assertNotIn(given, web)
        self.assertIn("persist-credentials: false", web)

    def test_the_window_checks_are_given_nothing_and_no_release_waits_for_them(self) -> None:
        found = jobs()
        self.assertRegex(found["window"], r"(?m)^    if: github\.event_name == 'pull_request'$")
        self.assertIn("          persist-credentials: false\n", found["window"])
        for given in ("secrets", "environment:", "permissions:", "github.token"):
            self.assertNotIn(given, found["window"])
        for name in found.keys() - {"window"}:
            self.assertNotRegex(found[name], r"(?m)^    needs:.*\bwindow\b")

    def test_the_job_that_opens_the_app_is_given_nothing_and_no_release_waits_for_it(self) -> None:
        found = jobs()
        opens = found["supported-macos"]
        self.assertRegex(opens, r"(?m)^    if: github\.event_name == 'pull_request'$")
        for given in ("secrets", "environment:", "permissions:", "github.token", "github["):
            self.assertNotIn(given, opens)
        # What the whole workflow is given, this job has too.
        everywhere = WORKFLOW.read_text().split("\njobs:\n", 1)[0]
        self.assertIn("\npermissions:\n  contents: read\n\n", everywhere)
        self.assertNotRegex(everywhere, r"(?m)^env:")
        self.assertIn("          persist-credentials: false\n", opens)
        # The app is handed on by a pull request only: a release run has files of its own to keep.
        for step in ("- name: Hand on the app just built\n", "- uses: actions/upload-artifact@"):
            given = found["scripts"].split(step)[1].split("\n      - ")[0]
            self.assertIn("        if: github.event_name == 'pull_request'\n", given)
        for name in ("notarize", "update-feed", "draft", "published"):
            self.assertNotIn("supported-macos", found[name])
            self.assertNotIn("built-app-for-ci", found[name])

    def test_no_other_job_builds_it_and_each_mac_build_takes_it(self) -> None:
        found = jobs()
        self.assertEqual(sorted(found), ["draft", "notarize", "published", "scripts", "supported-macos", "update-feed", "web", "window"])
        for name in found.keys() - {"web"}:
            for word in ("setup-node", "npm ci", "npm run", "npm install", " cache:", "web-build.sh make"):
                self.assertNotIn(word, found[name], name)
        for name in ("scripts", "notarize"):
            before, build = found[name].split("build-app.sh", 1)[0].rsplit("- name:", 1)
            self.assertIn("name: web-app", before, name)
            self.assertIn("WEB_BUILD: ${{ runner.temp }}/web", build, name)
        self.assertIn("needs: [web, scripts]", found["notarize"])

    def test_the_draft_takes_each_file_by_the_name_of_its_artifact(self) -> None:
        draft = jobs()["draft"]
        self.assertNotIn("pattern:", draft)
        names = re.findall(r"^          name: (\S.*)$", draft, flags=re.M)
        version = "${{ needs.notarize.outputs.version }}"
        self.assertEqual(names, [f"LoonInspect-{version}-arm64", f"LoonInspect-{version}-update-feed"])

    def test_the_mac_build_makes_one_only_when_it_is_handed_none(self) -> None:
        build = (MACOS / "scripts/build-app.sh").read_text()
        code = "\n".join(line for line in build.splitlines() if not line.lstrip().startswith("#"))
        handed, own = code.split('if [ -n "$web" ]; then', 1)[1].split("\nfi\n", 1)[0].split("\nelse\n")
        self.assertNotIn("web-build.sh", handed)
        self.assertIn('web-build.sh" make "$src/frontend" "$web" "$commit"', own)
        rest = code.replace(own, "")
        self.assertIn('"$macos/scripts/web-build.sh" check "$web" "$commit"\n', rest)
        self.assertIsNone(re.search(r"\b(npm|npx)\b|\$\(node\b|\bnode -", rest))


if __name__ == "__main__":
    unittest.main(verbosity=2)

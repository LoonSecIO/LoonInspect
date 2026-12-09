#!/usr/bin/env python3
"""Exercise macos/scripts/release-assets.sh against a fake gh.

The script puts the Mac app's files on a draft release (this repository's releases are
immutable, so a published one takes no more files), says what the draft still owes, and, after
publication, checks that the release carries them. No network, no GitHub account and no real
release is used: a fake `gh` answers from a JSON file and records every call that would have
changed something, and any command it does not expect.

The update feed (#1074) is exercised in both states. Until an update key is committed a release
owes no feed, and every test above the feed's own runs that way, with settings that name no key.
With a key committed a draft carries appcast.xml as its fourth file and a release without a feed
that holds is refused. The key is a throwaway one made inside each test (feed_fixtures.py); none
is in this file, and none is the real one.

Run with python3 macos/tests/test_release_assets.py. Needs bash and jq, which macOS and the
GitHub runners both ship.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # the tests leave nothing in the checkout, so a build after them still finds a clean tree
sys.path.insert(0, str(Path(__file__).resolve().parent))
import feed_fixtures  # noqa: E402

REPO = "example/looninspect"
HOME = "https://github.com/" + REPO
SHA = "a" * 40
OTHER = "b" * 40
FILES = ["LoonInspect-1.2.0-arm64.dmg", "LoonInspect-1.2.0-arm64.zip", "SHA256SUMS"]
FEED = "appcast.xml"
THREE = "LoonInspect-1.2.0-arm64.dmg, LoonInspect-1.2.0-arm64.zip and SHA256SUMS"
FOUR = "LoonInspect-1.2.0-arm64.dmg, LoonInspect-1.2.0-arm64.zip, SHA256SUMS and appcast.xml"
NO_KEY = "No update key is committed (macos/update-feed.conf), so this release owes no update feed and carries none."
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/release-assets.sh"

FAKE_GH = r"""#!/usr/bin/env python3
import json
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

args = sys.argv[1:]
state_path = Path(os.environ["TEST_STATE"])
state = json.loads(state_path.read_text())
repo = os.environ["GITHUB_REPOSITORY"]


def save():
    state_path.write_text(json.dumps(state))


def record(operation, **extra):
    state.setdefault("calls", []).append({"operation": operation, **extra})
    save()


def not_found():
    print(json.dumps({"message": "Not Found"}))
    print("gh: Not Found (HTTP 404)", file=sys.stderr)
    sys.exit(1)


def option(name):
    return args[args.index(name) + 1] if name in args else None


def assets(names):
    return [{"name": Path(n).name, "size": Path(n).stat().st_size, "state": "uploaded"} for n in names]


if args[:1] == ["api"]:
    path = [a for a in args[1:] if not a.startswith("--")][0]
    if state.get("fail") and state["fail"] in path:
        print("gh: Server Error (HTTP 502)", file=sys.stderr)
        sys.exit(1)
    if path == f"repos/{repo}/releases?per_page=100":
        print(json.dumps(state["releases"]))
    elif path.startswith(f"repos/{repo}/git/ref/tags/"):
        tag = path.rsplit("/", 1)[1]
        if tag not in state["tags"]:
            not_found()
        print(json.dumps({"ref": "refs/tags/" + tag, "object": state["tags"][tag]}))
    elif path.startswith(f"repos/{repo}/git/tags/"):
        print(json.dumps({"object": {"type": "commit", "sha": state["annotated"][path.rsplit("/", 1)[1]]}}))
    elif path.startswith(f"repos/{repo}/releases/tags/"):
        tag = path.rsplit("/", 1)[1]
        found = [r for r in state["releases"] if r["tag_name"] == tag and not r["draft"]]
        if not found:
            not_found()
        print(json.dumps(found[0]))
    elif path.startswith(f"repos/{repo}/actions/workflows/publish-images.yml/runs?"):
        query = parse_qs(urlsplit(path).query)
        runs = [r for r in state.get("runs", [])
                if r["head_sha"] == query["head_sha"][0] and r["conclusion"] == query["status"][0]]
        print(json.dumps({"total_count": len(runs), "workflow_runs": runs[:int(query["per_page"][0])]}))
    else:
        print("fake gh: unexpected api path " + path, file=sys.stderr)
        sys.exit(97)
elif args[:2] == ["release", "create"]:
    tag = args[2]
    files = [a for a in args[3:] if Path(a).is_file() and a != option("--notes-file")]
    record("create", tag=tag, draft="--draft" in args, prerelease="--prerelease" in args,
           target=option("--target"), title=option("--title"),
           body=Path(option("--notes-file")).read_text(), files=sorted(files))
    if state.get("refuse") == "create":
        print("HTTP 422: Validation Failed", file=sys.stderr)
        sys.exit(1)
    state["releases"].append({
        "tag_name": tag, "draft": "--draft" in args, "target_commitish": option("--target"),
        "html_url": f"https://github.example/{repo}/releases/tag/untagged-1", "assets": assets(files),
        "body": Path(option("--notes-file")).read_text(),
    })
    save()
elif args[:2] == ["release", "upload"]:
    tag = args[2]
    files = [a for a in args[3:] if Path(a).is_file()]
    record("upload", tag=tag, clobber="--clobber" in args, files=sorted(files))
    for release in state["releases"]:
        if release["tag_name"] == tag and release["draft"]:
            release["assets"] = assets(files)
    save()
elif args[:2] == ["release", "download"]:
    tag = args[2]
    if state.get("fail_download") == tag:
        print("gh: Server Error (HTTP 502)", file=sys.stderr)
        sys.exit(1)
    destination = Path(option("--dir"))
    destination.mkdir(parents=True, exist_ok=True)
    patterns = [args[i + 1] for i, a in enumerate(args) if a == "--pattern"]
    wanted = [source for source in Path(state.get("published", {}).get(tag, os.environ["TEST_PUBLISHED"])).iterdir()
              if not patterns or source.name in patterns]
    if not wanted:
        print("no assets match the file pattern", file=sys.stderr)
        sys.exit(1)
    for source in wanted:
        shutil.copy(source, destination / source.name)
    state.setdefault("downloads", []).append({"tag": tag, "files": sorted(source.name for source in wanted)})
    save()
else:
    record("unexpected", args=args)
    print("fake gh: unexpected command " + " ".join(args), file=sys.stderr)
    sys.exit(97)
"""


class ReleaseAssetsTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name)
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        (fake_bin / "gh").write_text(FAKE_GH)
        (fake_bin / "gh").chmod(0o755)
        self.state = self.root / "state.json"
        self.published = {}
        self.write_state()
        self.assets = self.build_files(self.root / "assets", "1.2.0")
        self.key = feed_fixtures.ThrowawayKey()
        self.env = {
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "TEST_STATE": str(self.state),
            "TEST_PUBLISHED": str(self.assets),
            "GITHUB_REPOSITORY": REPO,
            "SHA": SHA,
            "ASSETS": str(self.assets),
            "NOTES_ROOT": str(self.root / "checkout"),
            # No key committed, whatever macos/update-feed.conf holds on the day: keyed() commits one for a test.
            "UPDATE_FEED_CONFIG": str(feed_fixtures.settings(self.root, REPO, "")),
        }
        self.env.pop("GITHUB_STEP_SUMMARY", None)
        (self.root / "checkout/docs/releases").mkdir(parents=True)

    def tearDown(self):
        self.scratch.cleanup()

    def build_files(self, directory, version):
        directory.mkdir()
        lines = []
        for suffix in ("dmg", "zip"):
            name = f"LoonInspect-{version}-arm64.{suffix}"
            (directory / name).write_bytes(f"the {suffix} of {version}".encode())
            lines.append(f"{hashlib.sha256((directory / name).read_bytes()).hexdigest()}  {name}\n")
        (directory / "SHA256SUMS").write_text("".join(lines))
        return directory

    def write_state(self, releases=(), tags=None, **extra):
        self.state.write_text(json.dumps({"releases": list(releases), "tags": tags or {}, "annotated": {},
                                          "published": self.published, **extra}))

    def keyed(self, public_line=None):
        """Commit an update key, for this test: from here a release owes a feed."""
        line = self.key.public_line if public_line is None else public_line
        self.env["UPDATE_FEED_CONFIG"] = str(feed_fixtures.settings(self.root, REPO, line))

    def write_feed(self, tag="v1.2.0", build="10200.7.1", directory=None, **changes):
        """appcast.xml for `tag` beside its zip, signed by this test's key unless `changes` say otherwise."""
        directory = directory or self.assets
        archive = directory / f"LoonInspect-{tag[1:].split('-')[0]}-arm64.zip"
        (directory / FEED).write_bytes(feed_fixtures.feed(REPO, tag, build, archive, changes.pop("key", self.key), **changes))

    def earlier(self, tag, build, **changes):
        """A published release that carries a feed offering `build`, as GitHub lists it and serves its files."""
        version = tag[1:].split("-")[0]
        directory = self.build_files(self.root / f"published-{tag}", version)
        self.write_feed(tag, build, directory, **changes)
        self.published[tag] = str(directory)
        return self.release(tag, draft=False, assets=[path.name for path in directory.iterdir()])

    def downloads(self):
        return json.loads(self.state.read_text()).get("downloads", [])

    def release(self, tag, *, draft, target=SHA, assets=(), body=""):
        return {
            "tag_name": tag, "draft": draft, "target_commitish": target,
            "html_url": f"https://github.example/{REPO}/releases/tag/{tag}",
            "assets": [{"name": name, "size": 1, "state": "uploaded"} for name in assets], "body": body,
        }

    def notes(self, body):
        (self.root / "checkout/docs/releases/v1.2.0.md").write_text(f"# Notes\n\nStatus: draft.\n\n---\n\n{body}")

    def run_script(self, mode, tag, **env):
        return subprocess.run(
            ["bash", str(SCRIPT), mode], env={**self.env, "TAG": tag, **env}, cwd=self.root,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
        )

    def notice(self, result):
        (line,) = [line for line in result.stdout.splitlines() if line.startswith("::notice::")]
        return line

    def calls(self):
        return json.loads(self.state.read_text()).get("calls", [])

    def assert_refused(self, result, *phrases):
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("::error::", result.stdout)
        for phrase in phrases:
            self.assertIn(phrase, result.stdout)
        self.assertEqual(self.calls(), [], "a refusal must not create or upload anything")

    # --- draft ---------------------------------------------------------------------------

    def test_a_release_gets_a_draft_at_the_built_commit_with_its_notes(self):
        notes = self.root / "checkout/docs/releases/v1.2.0.md"
        notes.write_text("# Notes\n\nStatus: draft.\n\n---\n\nWhat ships.\n\n---\n\nA later rule stays.\n")
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        (call,) = self.calls()
        self.assertEqual(call["operation"], "create")
        self.assertTrue(call["draft"])
        self.assertFalse(call["prerelease"])
        self.assertEqual(call["target"], SHA)
        self.assertEqual(call["title"], "LoonInspect v1.2.0")
        self.assertEqual(call["body"], "\nWhat ships.\n\n---\n\nA later rule stays.\n")
        self.assertEqual(call["files"], ["LoonInspect-1.2.0-arm64.dmg", "LoonInspect-1.2.0-arm64.zip", "SHA256SUMS"])
        self.assertIn("::notice::Draft release v1.2.0 is ready", result.stdout)
        self.assertIn(f"It holds {THREE}, built from {SHA}.", result.stdout)
        self.assertIn("Nothing is published", result.stdout)
        self.assertIn("docs/releases/v1.2.0.md", result.stdout)

    def test_a_candidate_is_a_prerelease_with_a_one_line_note(self):
        result = self.run_script("draft", "v1.2.0-rc.1")
        self.assertEqual(result.returncode, 0, result.stdout)
        (call,) = self.calls()
        self.assertTrue(call["draft"])
        self.assertTrue(call["prerelease"])
        self.assertIn("Release candidate for v1.2.0.", call["body"])
        self.assertIn("Its notes carry no line marked to be filled in at the tag.", self.notice(result))

    def test_a_release_without_a_notes_file_says_so_in_the_draft(self):
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("docs/releases/v1.2.0.md was not found", self.calls()[0]["body"])
        self.assertIn("Its notes still carry 1 line marked", self.notice(result))

    # --- what the draft still owes -------------------------------------------------------

    def test_the_release_commit_is_written_where_the_notes_mark_it(self):
        self.notes("Release commit: *(filled in at the tag)*.\n\nWhat ships.\n")
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.calls()[0]["body"], f"\nRelease commit: `{SHA}`.\n\nWhat ships.\n")
        self.assertIn("with the commit written on its Release commit: line", self.notice(result))
        self.assertIn("Its notes carry no line marked to be filled in at the tag.", self.notice(result))

    def test_the_lines_a_person_fills_are_counted_and_quoted_and_the_draft_is_still_made(self):
        summary = self.root / "summary.md"
        self.notes("Release commit: *(filled in at the tag)*.\n\nCI run *(filled in at the tag)*, 50% of it.\n\n"
                   "Recorded at the tag *(filled in then)*: counts.\n")
        result = self.run_script("draft", "v1.2.0", GITHUB_STEP_SUMMARY=str(summary))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual([c["operation"] for c in self.calls()], ["create"])
        lines = ("    line 4: CI run *(filled in at the tag)*, 50% of it.\n"
                 "    line 6: Recorded at the tag *(filled in then)*: counts.")
        self.assertIn("Its notes still carry 2 lines marked to be filled in at the tag", self.notice(result))
        self.assertIn(lines.replace("%", "%25").replace("\n", "%0A"), self.notice(result))
        self.assertIn(f"\n\n{lines}\n\n", summary.read_text())

    def test_a_refilled_draft_is_read_for_its_notes_as_they_stand(self):
        draft = self.release("v1.2.0", draft=True, assets=["SHA256SUMS"], body="CI run *(filled in then)*.\r\n")
        self.write_state(releases=[draft])
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("still carry 1 line marked to be filled in at the tag", self.notice(result))
        self.assertIn("%0A    line 1: CI run *(filled in then)*.%0A", self.notice(result))

    def test_a_commit_publish_images_built_is_said_to_have_its_images(self):
        run = "https://github.example/actions/runs/7"
        self.write_state(runs=[{"head_sha": SHA, "conclusion": "success", "html_url": run}])
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"Publish images succeeded for {SHA} ({run})", self.notice(result))
        self.assertNotIn("no images yet", result.stdout)

    def test_a_commit_without_images_is_given_the_command_and_nothing_is_started(self):
        self.write_state(runs=[
            {"head_sha": OTHER, "conclusion": "success", "html_url": "https://github.example/actions/runs/8"},
            {"head_sha": SHA, "conclusion": "failure", "html_url": "https://github.example/actions/runs/9"},
        ])
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"No Publish images run for {SHA} has succeeded, so this commit has no images yet", self.notice(result))
        self.assertIn('run gh workflow run "Publish images" --ref main', self.notice(result))
        self.assertEqual([c["operation"] for c in self.calls()], ["create"], "the draft asks about images, never starts them")

    def test_an_unanswered_question_about_images_is_said_and_the_draft_still_stands(self):
        self.write_state(fail="actions/workflows")
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual([c["operation"] for c in self.calls()], ["create"])
        self.assertIn("HTTP 502", result.stdout)
        self.assertIn(f"Publish images run of {SHA} failed. That is not the same as there being none: "
                      "the question went unanswered", self.notice(result))
        self.assertNotIn("no images yet", result.stdout)

    def test_an_existing_tag_on_the_built_commit_is_used(self):
        self.write_state(tags={"v1.2.0": {"type": "commit", "sha": SHA}})
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual([c["operation"] for c in self.calls()], ["create"])

    def test_a_second_run_of_the_same_commit_refills_its_draft(self):
        self.write_state(releases=[self.release("v1.2.0", draft=True, assets=["SHA256SUMS"])])
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        (call,) = self.calls()
        self.assertEqual(call["operation"], "upload")
        self.assertTrue(call["clobber"])
        self.assertIn("its title and notes were left as they were", result.stdout)

    def test_a_published_release_takes_no_more_files(self):
        self.write_state(releases=[self.release("v1.2.0", draft=False)], tags={"v1.2.0": {"type": "commit", "sha": SHA}})
        self.assert_refused(self.run_script("draft", "v1.2.0"), "v1.2.0 is already published", "immutable", "next version")

    def test_a_tag_on_another_commit_never_moves(self):
        self.write_state(tags={"v1.2.0": {"type": "commit", "sha": OTHER}})
        self.assert_refused(self.run_script("draft", "v1.2.0"), f"already names {OTHER}", "never moves")

    def test_an_annotated_tag_is_followed_to_its_commit(self):
        self.write_state(tags={"v1.2.0": {"type": "tag", "sha": "c" * 40}}, annotated={"c" * 40: OTHER})
        self.assert_refused(self.run_script("draft", "v1.2.0"), f"already names {OTHER}")

    def test_a_draft_from_another_commit_is_left_alone(self):
        self.write_state(releases=[self.release("v1.2.0", draft=True, target=OTHER)])
        self.assert_refused(self.run_script("draft", "v1.2.0"), f"was made from {OTHER}", "delete it under Releases")

    def test_two_drafts_of_one_name_are_not_guessed_between(self):
        self.write_state(releases=[self.release("v1.2.0", draft=True), self.release("v1.2.0", draft=True)])
        self.assert_refused(self.run_script("draft", "v1.2.0"), "There are 2 drafts named v1.2.0")

    def test_an_unanswered_question_is_not_read_as_no_release(self):
        self.write_state(fail="releases?per_page")
        self.assert_refused(self.run_script("draft", "v1.2.0"), "HTTP 502", "the question went unanswered")

    def test_files_that_do_not_match_their_sums_are_not_uploaded(self):
        (self.assets / "LoonInspect-1.2.0-arm64.dmg").write_bytes(b"damaged")
        self.assert_refused(self.run_script("draft", "v1.2.0"), "do not match their SHA256SUMS")

    def test_a_tag_for_another_version_than_the_built_files_is_refused(self):
        self.assert_refused(self.run_script("draft", "v1.3.0"), "There is no LoonInspect-1.3.0-arm64.dmg")

    def test_a_name_that_is_not_a_version_is_refused(self):
        self.assert_refused(self.run_script("draft", "latest"), "'latest' is not a version tag")

    def test_a_refused_draft_says_a_second_run_fills_it(self):
        self.write_state(refuse="create")
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("GitHub refused the draft release for v1.2.0", result.stdout)
        self.assertIn("a second run of the same commit fills it", result.stdout)

    # --- check ---------------------------------------------------------------------------

    def test_a_published_release_with_its_files_and_no_line_left_to_fill_passes(self):
        candidate = ("Release candidate for v1.2.0. It exists to prove the release workflows at a publication;"
                     " use v1.2.0 when it is published.\n")
        self.write_state(releases=[
            self.release("v1.2.0-rc.1", draft=False, assets=FILES, body=candidate),
            self.release("v1.2.0", draft=False, assets=FILES, body=f"Release commit: `{SHA}`.\r\n"),
        ])
        for tag in ("v1.2.0-rc.1", "v1.2.0"):
            result = self.run_script("check", tag)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("both files match their sums", result.stdout)

    def test_a_release_published_with_a_line_still_marked_fails_and_names_it(self):
        body = f"Release commit: `{SHA}`.\r\n\r\nRecorded at the tag *(filled in at the tag)*: the CI run.\r\n"
        self.write_state(releases=[self.release("v1.2.0", draft=False, assets=FILES, body=body)])
        result = self.run_script("check", "v1.2.0")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("::error::v1.2.0 was published with 1 line of its notes still marked to be filled in at the tag",
                      result.stdout)
        self.assertIn("the body of an immutable release can still be edited", result.stdout)
        self.assertIn("%0A    line 3: Recorded at the tag *(filled in at the tag)*: the CI run.", result.stdout)
        self.assertNotIn("%0D", result.stdout)
        self.assertNotIn("::notice::", result.stdout)

    def test_a_release_short_of_both_its_files_and_its_notes_hears_of_both(self):
        body = "Release commit: *(filled in at the tag)*.\n"
        self.write_state(releases=[self.release("v1.2.0", draft=False, assets=["SHA256SUMS"], body=body)])
        self.assert_refused(self.run_script("check", "v1.2.0"), "still marked to be filled in at the tag", "published without")

    def test_a_release_published_without_the_app_names_what_is_missing_and_the_way_out(self):
        self.write_state(releases=[self.release("v1.2.0-rc.1", draft=False, assets=["SHA256SUMS"])])
        self.assert_refused(
            self.run_script("check", "v1.2.0-rc.1"),
            "published without LoonInspect-1.2.0-arm64.dmg LoonInspect-1.2.0-arm64.zip,",
            "immutable", "The container images are not affected", "Run workflow, on main, with the next tag",
        )

    def test_published_files_that_do_not_match_their_sums_are_called_out(self):
        self.write_state(releases=[self.release("v1.2.0", draft=False, assets=FILES)])
        (self.assets / "LoonInspect-1.2.0-arm64.zip").write_bytes(b"swapped")
        result = self.run_script("check", "v1.2.0")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("do not match the SHA256SUMS published beside them", result.stdout)

    # --- the update feed: before a key is committed ---------------------------------------

    def test_until_a_key_is_committed_a_draft_carries_three_files_and_says_no_feed_is_owed(self):
        summary = self.root / "summary.md"
        self.write_feed()  # a feed left among the files is not this release's to carry
        result = self.run_script("draft", "v1.2.0", GITHUB_STEP_SUMMARY=str(summary))
        self.assertEqual(result.returncode, 0, result.stdout)
        (call,) = self.calls()
        self.assertEqual(call["files"], FILES)
        self.assertIn(f"It holds {THREE}, built from {SHA}.", self.notice(result))
        self.assertIn(NO_KEY, self.notice(result))
        self.assertIn(f"\n\n{NO_KEY}\n\n", summary.read_text())
        self.assertEqual(self.downloads(), [], "no other release is asked for a feed")

    def test_until_a_key_is_committed_a_published_release_is_checked_as_it_always_was(self):
        self.write_feed()
        self.write_state(releases=[self.release("v1.2.0", draft=False, assets=[*FILES, FEED])])
        result = self.run_script("check", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.notice(result), f"::notice::v1.2.0 carries {THREE}, and both files match their sums. {NO_KEY}")
        self.assertEqual(self.downloads(), [{"tag": "v1.2.0", "files": FILES}])

    def test_settings_that_are_missing_touch_no_release(self):
        for mode in ("draft", "check"):
            self.assert_refused(self.run_script(mode, "v1.2.0", UPDATE_FEED_CONFIG=str(self.root / "no-such.conf")),
                                "update-feed-conf: there is no", "Restore macos/update-feed.conf from main", "No release was touched.")

    # --- the update feed: a draft, once a key is committed ---------------------------------

    def test_once_a_key_is_committed_a_draft_carries_the_feed_as_its_fourth_file(self):
        summary = self.root / "summary.md"
        self.keyed()
        self.write_feed()
        result = self.run_script("draft", "v1.2.0", GITHUB_STEP_SUMMARY=str(summary))
        self.assertEqual(result.returncode, 0, result.stdout)
        (call,) = self.calls()
        self.assertEqual(call["operation"], "create")
        self.assertEqual(call["files"], [*FILES, FEED])
        holds = ("appcast.xml is signed by the committed update key and offers 1.2.0 (build 10200.7.1) from "
                 f"{HOME}/releases/download/v1.2.0/LoonInspect-1.2.0-arm64.zip. No earlier release carries a feed, "
                 "so there was no build number for this one to be higher than.")
        self.assertIn(f"It holds {FOUR}, built from {SHA}.", self.notice(result))
        self.assertIn(holds, self.notice(result))
        self.assertIn(f"\n\n{holds}\n\n", summary.read_text())
        self.assertNotIn(NO_KEY, result.stdout)

    def test_a_candidates_feed_is_carried_when_it_is_in_the_candidate_channel_and_refused_when_it_is_not(self):
        self.keyed()
        self.write_feed("v1.2.0-rc.1")
        result = self.run_script("draft", "v1.2.0-rc.1")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(self.calls()[0]["prerelease"])
        self.assertEqual(self.calls()[0]["files"], [*FILES, FEED])
        self.assertIn("in the channel 'candidate'", self.notice(result))

        self.write_state()
        self.write_feed("v1.2.0-rc.1", channel="")
        self.assert_refused(self.run_script("draft", "v1.2.0-rc.1"),
                            "v1.2.0-rc.1 is a candidate and its item is in no channel, not in the channel 'candidate'",
                            "would be offered to every app that reads the feed", "Nothing was uploaded.")
        self.write_feed("v1.2.0", channel="candidate")
        self.assert_refused(self.run_script("draft", "v1.2.0"), "v1.2.0 is a release and its item is in the channel 'candidate'",
                            "no app would be offered this release", "Nothing was uploaded.")

    def test_a_draft_that_owes_a_feed_and_has_none_is_refused_and_points_at_the_feed_job(self):
        self.keyed()
        self.assert_refused(
            self.run_script("draft", "v1.2.0"),
            "An update key is committed (macos/update-feed.conf), so a release owes its signed update feed, and there is "
            "no appcast.xml among the built files", "Nothing was uploaded, and no draft was made for v1.2.0",
            "The workflow's update feed job makes the feed between the notarize job and this one: open it in this run",
            "run macOS release again from main (docs/troubleshooting.md §25)")

    def test_a_feed_signed_by_another_key_is_not_uploaded(self):
        self.keyed()
        self.write_feed(key=feed_fixtures.ThrowawayKey())
        self.assert_refused(
            self.run_script("draft", "v1.2.0"),
            "The update feed among the built files for v1.2.0 (appcast.xml) is not signed by the update key committed in "
            "macos/update-feed.conf (SUPublicEDKey)", "An installed app carries that key, so it would refuse this feed",
            "Nothing was uploaded.", "the feed was changed between that job and this one: run macOS release again from "
            "main with the same tag")

    def test_a_feed_with_no_signature_is_not_uploaded(self):
        self.keyed()
        self.write_feed(signed=False)
        self.assert_refused(self.run_script("draft", "v1.2.0"), "carries no signature",
                            "an installed app refuses a feed without one", "Nothing was uploaded.",
                            "run macOS release again from main with the same tag")

    def test_a_feed_naming_another_releases_archive_is_not_uploaded(self):
        self.keyed()
        other = f"{HOME}/releases/download/v1.1.0/LoonInspect-1.1.0-arm64.zip"
        self.write_feed(url=other)
        self.assert_refused(
            self.run_script("draft", "v1.2.0"), "is signed by the committed update key and does not describe this release",
            f"the archive it names is '{other}', and this release's zip is {HOME}/releases/download/v1.2.0/LoonInspect-1.2.0-arm64.zip",
            "so an installed app would download another release's archive, or nothing", "Nothing was uploaded.",
            "check that the run was given v1.2.0, then run macOS release again from main with the same tag")

    def test_a_feed_whose_signature_is_for_another_archive_is_not_uploaded(self):
        self.keyed()
        self.write_feed()
        zip_file = self.assets / "LoonInspect-1.2.0-arm64.zip"
        zip_file.write_bytes(b"the zip of 1.2.O")  # the same length, another file
        sums = self.assets / "SHA256SUMS"
        sums.write_text(sums.read_text().splitlines()[0] + f"\n{hashlib.sha256(zip_file.read_bytes()).hexdigest()}  {zip_file.name}\n")
        self.assert_refused(self.run_script("draft", "v1.2.0"),
                            "the signature it gives for LoonInspect-1.2.0-arm64.zip does not verify against that file with the "
                            "committed key (the zip beside it)", "would throw this one away", "Nothing was uploaded.",
                            "The zip or the feed changed between the feed job and this one")

    def test_a_build_number_that_did_not_increase_is_refused_and_says_how_it_happens(self):
        self.keyed()
        before = [
            self.earlier("v1.1.0", "10100.60.1"),
            self.earlier("v1.2.0-rc.1", "10200.72.1"),  # the release before v1.2.0, in version order
            self.earlier("v1.3.0", "10300.90.1"),       # above it: not the one to be higher than
            self.release("v1.2.0-rc.2", draft=True, assets=[*FILES, FEED]),  # a draft is not a release yet
            self.release("v1.2.0-rc.0", draft=False, assets=FILES),          # published before the key: carries no feed
        ]
        for build in ("10200.72.1", "10200.0.202612052122"):  # the same build again, and one made by hand
            self.write_state(releases=before)
            self.write_feed(build=build)
            self.assert_refused(
                self.run_script("draft", "v1.2.0"),
                f"offers build {build}, and the feed of v1.2.0-rc.1, the release before it, offers build 10200.72.1, which is not lower",
                "Sparkle orders releases by this number and never installs a lower one over a higher",
                "a build made by hand, which has 0 where the run number goes, does not", "Nothing was uploaded.",
                "Build v1.2.0 with the workflow: run macOS release again from main with the same tag")
            self.assertEqual(self.downloads(), [{"tag": "v1.2.0-rc.1", "files": [FEED]}])

    def test_a_higher_build_number_names_the_release_it_was_compared_with(self):
        self.keyed()
        self.write_state(releases=[self.earlier("v1.1.0", "10100.60.1"), self.earlier("v1.2.0-rc.1", "10200.72.1")])
        self.write_feed(build="10200.100.1")  # 100 is higher than 72 as a number, though not as text
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Its build number is higher than v1.2.0-rc.1's, 10200.72.1.", self.notice(result))
        self.assertEqual([c["operation"] for c in self.calls()], ["create"])

    def test_an_earlier_feed_that_cannot_be_fetched_is_not_read_as_no_earlier_feed(self):
        self.keyed()
        self.write_feed()
        self.write_state(releases=[self.earlier("v1.1.0", "10100.60.1")], fail_download="v1.1.0")
        self.assert_refused(self.run_script("draft", "v1.2.0"), "HTTP 502",
                            "Could not download appcast.xml from v1.1.0, the release before v1.2.0",
                            "whether v1.2.0's build number is higher went unanswered", "That is not the same as it being higher",
                            "Nothing was uploaded. Run the workflow again.")

    def test_an_earlier_feed_that_cannot_be_read_is_said_and_the_draft_is_made(self):
        self.keyed()
        self.write_feed()
        earlier = self.earlier("v1.1.0", "10100.60.1")
        (Path(self.published["v1.1.0"]) / FEED).write_text("<rss><channel></channel></rss>")
        self.write_state(releases=[earlier])
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("The feed of v1.1.0, the release before it, could not be read for a build number", self.notice(result))
        self.assertIn("so the two were not compared", self.notice(result))

    def test_a_second_run_of_the_same_commit_replaces_all_four_files(self):
        self.keyed()
        self.write_feed()
        self.write_state(releases=[self.release("v1.2.0", draft=True, assets=["SHA256SUMS"])])
        result = self.run_script("draft", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        (call,) = self.calls()
        self.assertEqual((call["operation"], call["clobber"], call["files"]), ("upload", True, [*FILES, FEED]))
        self.assertIn("its four files were replaced", result.stdout)

    def test_a_committed_key_that_is_not_a_key_is_refused_and_says_what_one_is(self):
        self.keyed("AAAA")
        self.write_feed()
        self.assert_refused(self.run_script("draft", "v1.2.0"),
                            "The update key committed in macos/update-feed.conf (SUPublicEDKey) is not an Ed25519 public key",
                            "the one line Sparkle's generate_keys -p prints, and what is committed decodes to 3 bytes",
                            "Nothing was uploaded.", "Correct the line in a pull request (macos/README.md, The update feed's key)")

    # --- the update feed: after publication, once a key is committed -----------------------

    def test_a_published_release_whose_feed_holds_passes_and_says_what_the_feed_offers(self):
        self.keyed()
        self.write_feed(build="10200.73.1")
        self.write_state(releases=[self.earlier("v1.2.0-rc.1", "10200.72.1"),
                                   self.release("v1.2.0", draft=False, assets=[*FILES, FEED], body=f"Release commit: `{SHA}`.\n")])
        result = self.run_script("check", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.notice(result), (
            f"::notice::v1.2.0 carries {FOUR}, and both files match their sums. appcast.xml is signed by the committed update "
            f"key and offers 1.2.0 (build 10200.73.1) from {HOME}/releases/download/v1.2.0/LoonInspect-1.2.0-arm64.zip. "
            "Its build number is higher than v1.2.0-rc.1's, 10200.72.1."))
        self.assertEqual(self.downloads(), [{"tag": "v1.2.0", "files": [*FILES, FEED]}, {"tag": "v1.2.0-rc.1", "files": [FEED]}])

    def test_a_release_published_without_its_feed_says_what_installed_apps_see_and_the_way_out(self):
        self.keyed()
        self.write_state(releases=[self.release("v1.2.0", draft=False, assets=FILES),
                                   self.release("v1.2.0-rc.1", draft=False, assets=FILES)])
        address = f"{HOME}/releases/latest/download/appcast.xml"
        way_out = ("Publish the next version from a draft the workflow makes: Actions › macOS release › Run workflow, on main, "
                   "with the next tag (after a candidate, the next -rc.N), then publish that draft (macos/README.md, Release).")
        self.assert_refused(
            self.run_script("check", "v1.2.0"),
            "v1.2.0 was published without appcast.xml, the signed update feed a release owes once an update key is committed "
            "(macos/update-feed.conf)", "so no installed app is offered v1.2.0 from inside the app", "immutable",
            f"it is the one the address installed apps ask leads to ({address}), and that address answers Not Found until a "
            "later release carries a feed: Check for Updates fails in every installed app until then",
            "The disk image on v1.2.0 still installs by hand", "or a draft is published that the workflow did not make", way_out)
        self.assert_refused(
            self.run_script("check", "v1.2.0-rc.1"), "v1.2.0-rc.1 was published without appcast.xml",
            f"v1.2.0-rc.1 is a prerelease, so the address installed apps ask ({address}) is not affected", way_out)
        self.assertEqual(self.downloads(), [])

    def test_a_published_feed_that_does_not_hold_is_called_out_with_the_way_out(self):
        self.keyed()
        self.write_state(releases=[self.release("v1.2.0", draft=False, assets=[*FILES, FEED])])
        way_out = "Publish the next version from a draft the workflow makes"
        cases = [
            (dict(key=feed_fixtures.ThrowawayKey()),
             ["The update feed published on v1.2.0 (appcast.xml) is not signed by the update key committed in macos/update-feed.conf",
              "No installed app will take v1.2.0 from inside the app; its disk image still installs by hand",
              "This happens when a release is created by hand, or its feed replaced, instead of publishing the draft the workflow made"]),
            (dict(signed=False), ["carries no signature"]),
            (dict(url=f"{HOME}/releases/download/v1.1.0/LoonInspect-1.1.0-arm64.zip"),
             ["does not describe this release", "so an installed app would download another release's archive, or nothing"]),
            (dict(archive_key=feed_fixtures.ThrowawayKey()),
             ["does not verify against that file with the committed key (the zip published beside it)"]),
        ]
        for changes, phrases in cases:
            self.write_feed(**changes)
            self.assert_refused(self.run_script("check", "v1.2.0"), *phrases, way_out,
                                "A published release here takes no more files, so this one cannot be mended.")

    def test_a_published_build_number_that_did_not_increase_is_called_out(self):
        self.keyed()
        self.write_feed(build="10200.0.202612052122")
        self.write_state(releases=[self.earlier("v1.2.0-rc.1", "10200.72.1"),
                                   self.release("v1.2.0", draft=False, assets=[*FILES, FEED])])
        self.assert_refused(self.run_script("check", "v1.2.0"),
                            "offers build 10200.0.202612052122, and the feed of v1.2.0-rc.1, the release before it, offers build "
                            "10200.72.1, which is not lower", "a Mac on v1.2.0-rc.1 would not be offered v1.2.0",
                            "Publish the next version from a draft the workflow makes")

    def test_after_publication_an_earlier_feed_that_cannot_be_fetched_is_unanswered_and_the_job_can_be_run_again(self):
        self.keyed()
        self.write_feed()
        self.write_state(releases=[self.earlier("v1.1.0", "10100.60.1"), self.release("v1.2.0", draft=False, assets=[*FILES, FEED])],
                         fail_download="v1.1.0")
        self.assert_refused(self.run_script("check", "v1.2.0"), "Could not download appcast.xml from v1.1.0, the release before v1.2.0",
                            "went unanswered", "Re-run this job: the release is not changed by it.")

    def test_a_release_short_of_its_notes_and_its_feed_hears_of_both(self):
        self.keyed()
        body = "Release commit: *(filled in at the tag)*.\n"
        self.write_state(releases=[self.release("v1.2.0", draft=False, assets=FILES, body=body)])
        self.assert_refused(self.run_script("check", "v1.2.0"), "still marked to be filled in at the tag",
                            "was published without appcast.xml")


if __name__ == "__main__":
    unittest.main()

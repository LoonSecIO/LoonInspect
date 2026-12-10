"""What build-app.sh stamps into the bundle's Info.plist for each state of macos/update-feed.conf (#1087).

Run with python3 macos/tests/test_update_feed_stamp.py. It runs macos/scripts/stamp-update-feed.sh,
the step build-app.sh takes, against copies of the scripts and of shell/Info.plist in a temporary
directory, so each state of the committed file can be laid out without touching it. Nothing is built
or signed, no keychain is read, and no signing identity is looked up: the identity is an argument.
"""

import base64
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MACOS = Path(__file__).resolve().parents[1]
FEED = "https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml"
WALK_FEED = "http://127.0.0.1:8765/latest/download/appcast.xml"
KEY = base64.b64encode(os.urandom(32)).decode()  # made up for each run: no key of anyone's
DEVELOPER_ID = "Developer ID Application: Example Person (ABCDE12345)"
# What every build carries, key or none: Sparkle's schedule off, and the three settings that leave the
# signature the only say over what is installed (docs/spikes/macos-in-app-update.md).
SEALED = {
    "SUEnableAutomaticChecks": False,
    "SUAllowsAutomaticUpdates": False,
    "SURequireSignedFeed": True,
    "SUVerifyUpdateBeforeExtraction": True,
    "SUSignedFeedFailureExpirationInterval": 0.0,
}


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("plutil"), "requires macOS and plutil")
class StampTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="looninspect-stamp-tests-"))
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "macos/scripts").mkdir(parents=True)
        for name in ("stamp-update-feed.sh", "update-feed-conf.sh"):
            shutil.copy2(MACOS / "scripts" / name, self.root / "macos/scripts" / name)
        self.plist = self.root / "Info.plist"
        shutil.copy2(MACOS / "shell/Info.plist", self.plist)

    def commit(self, feed, key):
        """The state of macos/update-feed.conf, in the place the copied scripts read as the committed file."""
        (self.root / "macos/update-feed.conf").write_text(f"# a test's state\nSUFeedURL={feed}\nSUPublicEDKey={key}\n")

    def stamp(self, identity, conf=None, path=None):
        env = {name: value for name, value in os.environ.items() if name != "UPDATE_FEED_CONFIG"}
        if conf is not None:
            env["UPDATE_FEED_CONFIG"] = str(conf)
        if path is not None:
            env["PATH"] = f"{path}:{env['PATH']}"
        return subprocess.run(
            ["bash", str(self.root / "macos/scripts/stamp-update-feed.sh"), str(self.plist), identity],
            env=env, capture_output=True, text=True, timeout=30, check=False,
        )

    def stamped(self):
        with open(self.plist, "rb") as handle:
            return {name: value for name, value in plistlib.load(handle).items() if name.startswith("SU")}

    def test_the_committed_plist_carries_no_feed_and_no_key(self):
        # Both come from update-feed.conf at build time, so a plist edit cannot give a build a feed or a key.
        with open(MACOS / "shell/Info.plist", "rb") as handle:
            self.assertEqual({name for name in plistlib.load(handle) if name.startswith("SU")}, set())

    def test_no_key_stamps_neither_and_the_rest_whatever_the_identity(self):
        self.commit(FEED, "")
        for identity in ("-", DEVELOPER_ID):
            with self.subTest(identity=identity):
                result = self.stamp(identity)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.stamped(), SEALED)
                self.assertIn("in-app update is off in this build: macos/update-feed.conf has no update key (SUPublicEDKey "
                              "is empty), so neither SUFeedURL nor SUPublicEDKey was stamped", result.stdout)

    def test_no_key_says_one_line_whichever_stream_plutil_complains_on(self):
        # Asked to remove a key that is not there, plutil fails and says so ("Could not modify plist, error: No value
        # to remove at key path …", or without the first words): on stderr on one macOS, and on stdout on the hosted
        # macos-15 runner, where every build without a key then showed two lines that read as errors above the one
        # that says the updater is off. The shim is the real plutil saying everything on stdout, as the runner's does.
        shim = self.root / "runner-plutil"
        shim.mkdir()
        (shim / "plutil").write_text('#!/bin/bash\n/usr/bin/plutil "$@" 2>&1\n')
        (shim / "plutil").chmod(0o755)
        self.commit(FEED, "")
        for plutil, path in (("this Mac's", None), ("the runner's", shim)):
            # A plist that carries neither, as build-app.sh's does, and one that carries both, which lose them.
            for carried in ({}, {"SUFeedURL": WALK_FEED, "SUPublicEDKey": KEY}):
                with self.subTest(plutil=plutil, carried=sorted(carried)):
                    with open(MACOS / "shell/Info.plist", "rb") as handle:
                        info = plistlib.load(handle)
                    with open(self.plist, "wb") as handle:
                        plistlib.dump(info | carried, handle)
                    result = self.stamp("-", path=path)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    for complaint in ("Could not modify plist", "No value to remove"):
                        self.assertNotIn(complaint, result.stdout + result.stderr)
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
                    self.assertTrue(result.stdout.startswith("build-app: in-app update is off in this build: "), result.stdout)
                    self.assertEqual(self.stamped(), SEALED)

    def test_both_committed_are_stamped_whatever_the_identity(self):
        self.commit(FEED, KEY)
        for identity in ("-", DEVELOPER_ID):
            with self.subTest(identity=identity):
                result = self.stamp(identity)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.stamped(), SEALED | {"SUFeedURL": FEED, "SUPublicEDKey": KEY})
                self.assertIn(f"in-app update is on in this build, stamped from macos/update-feed.conf: SUFeedURL {FEED}, "
                              f"SUPublicEDKey {KEY}.", result.stdout)

    def test_another_feed_and_key_are_stamped_only_into_an_ad_hoc_build(self):
        self.commit(FEED, "")
        walk = self.root / "walk.conf"
        walk.write_text(f"SUFeedURL={WALK_FEED}\nSUPublicEDKey={KEY}\n")
        result = self.stamp("-", walk)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.stamped(), SEALED | {"SUFeedURL": WALK_FEED, "SUPublicEDKey": KEY})
        self.assertIn(f"stamped from {walk} (UPDATE_FEED_CONFIG, an ad-hoc build: not the committed values): "
                      f"SUFeedURL {WALK_FEED}, SUPublicEDKey {KEY}.", result.stdout)

        shutil.copy2(MACOS / "shell/Info.plist", self.plist)
        refused = self.stamp(DEVELOPER_ID, walk)
        self.assertEqual(refused.returncode, 1, refused.stdout)
        self.assertIn(f"UPDATE_FEED_CONFIG names {walk}, a feed address and update key other than the committed ones in "
                      f"macos/update-feed.conf, and this build would be signed as {DEVELOPER_ID}. Only an ad-hoc build "
                      "(SIGN_IDENTITY=-)", refused.stderr)
        self.assertIn("Unset UPDATE_FEED_CONFIG to build with the committed values.", refused.stderr)
        self.assertEqual(self.stamped(), {}, "a refusal stamps nothing")

        # Naming the committed file itself is no other feed: a signed build may.
        self.commit(FEED, KEY)
        named = self.stamp(DEVELOPER_ID, self.root / "macos/update-feed.conf")
        self.assertEqual(named.returncode, 0, named.stderr)
        self.assertEqual(self.stamped(), SEALED | {"SUFeedURL": FEED, "SUPublicEDKey": KEY})

    def test_a_key_or_feed_no_build_could_use_stops_the_build_with_its_sentence(self):
        for feed, key, sentence in [
            (FEED, "not-a-key", "the update key in macos/update-feed.conf (SUPublicEDKey) is not an Ed25519 public key"),
            (FEED, KEY[:-2] + "==", "is not an Ed25519 public key"),
            ("", KEY, "macos/update-feed.conf has an update key (SUPublicEDKey) and no feed address (SUFeedURL)"),
            ("http://github.com/appcast.xml", KEY, "the feed address in macos/update-feed.conf (SUFeedURL) is "
                                                   "'http://github.com/appcast.xml', which is not an address this build may read"),
        ]:
            with self.subTest(feed=feed, key=key):
                self.commit(feed, key)
                shutil.copy2(MACOS / "shell/Info.plist", self.plist)
                result = self.stamp("-")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(sentence, result.stderr)
                self.assertNotIn("SUFeedURL", self.stamped())

    def test_build_app_stamps_before_it_builds_and_the_bundle_gets_that_plist(self):
        script = (MACOS / "scripts/build-app.sh").read_text()
        stamp = script.index('"$macos/scripts/stamp-update-feed.sh" "$info_plist" "$identity"')
        self.assertLess(script.index('identity=$("$macos/scripts/sign-identity.sh")'), stamp)
        self.assertLess(stamp, script.index('step "runtimes'))
        self.assertIn('cp "$info_plist" "$app/Contents/Info.plist"', script)
        self.assertNotIn('cp "$macos/shell/Info.plist" "$app/', script)


if __name__ == "__main__":
    unittest.main(verbosity=2)

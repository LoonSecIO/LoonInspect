#!/usr/bin/env python3
"""Exercise macos/scripts/make-appcast.sh and macos/scripts/update_feed.py, the Mac app's update feed (#1074).

Four layers, each standing on the one before:

  FeedCheckerTest   update_feed.py alone: how a feed's signed part is delimited, the Ed25519 check
                    against RFC 8032's published vectors, the order of tags and build numbers.
                    Runs anywhere python3 does.
  MakeAppcastTest   make-appcast.sh against stand-ins for Sparkle's generate_appcast and
                    sign_update: every refusal and its next step, and that the signing key is in
                    no argument, environment, file or log. Runs anywhere bash and python3 do.
  CryptoKitTest     the verifier, and the tests' own signer, against Apple's CryptoKit. macOS.
  RealSparkleTest   make-appcast.sh with Sparkle's own tools, at the release Package.resolved pins:
                    a feed the real tools signed is accepted by Sparkle's sign_update --verify, by
                    update_feed.py and by CryptoKit, and one changed byte is refused by all three.
                    macOS, with the tools already fetched (any build of the app fetches them).

Every key here is made inside a test from the system's random source and is gone when the test
ends (feed_fixtures.ThrowawayKey). No key is in this file or beside it, and none is the real one.

Run with python3 macos/tests/test_make_appcast.py. Without Sparkle's tools or swiftc the last two
layers are skipped and say so; LOONINSPECT_REQUIRE_SPARKLE=1 makes that a failure instead (the
pull request check sets it after its build). LOONINSPECT_BUILT_APP=<path to a built
LoonInspect.app> also holds that build to its key: one that carries the committed key (every build
from 1.6.0) must carry exactly it and is refused a feed signed with any other; one with no key gets a
feed from its zip. Nothing here launches an app.
"""

import atexit
import base64
import hashlib
import json
import os
import plistlib
import pty
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # the tests leave nothing in the checkout, so a build after them still finds a clean tree
sys.path.insert(0, str(Path(__file__).resolve().parent))
import feed_fixtures  # noqa: E402
from feed_fixtures import MACOS, MINIMUM_SYSTEM, SCRIPTS, ThrowawayKey, update_feed  # noqa: E402

REPO = "example/looninspect"
HOME = "https://github.com/" + REPO
SCRIPT = SCRIPTS / "make-appcast.sh"
CHECKER = SCRIPTS / "update_feed.py"
PINNED = MACOS / "build/swift/artifacts/sparkle/Sparkle/bin"
REQUIRED = os.environ.get("LOONINSPECT_REQUIRE_SPARKLE") == "1"
BUILT_APP = os.environ.get("LOONINSPECT_BUILT_APP", "")
SECRET = "the secret MACOS_UPDATE_FEED_PRIVATE_KEY of the environment macos-update-feed"

# Stands where generate_appcast and sign_update stand, one file under both names. It reads the key
# as they do (one line on standard input, for --ed-key-file -), signs with it, and writes down what
# it was started with: never the key, only whether the key was anywhere it must not be.
FAKE_TOOL = r'''#!/usr/bin/env python3
import base64
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.environ["FAKE_FIXTURES"])
import feed_fixtures

update_feed = feed_fixtures.update_feed
tool = Path(sys.argv[0]).name
args = sys.argv[1:]
modes = os.environ.get("FAKE_MODE", "").split(",")
valued = {"--ed-key-file", "--download-url-prefix", "--link", "--maximum-deltas", "-o", "--channel"}
options, flags, paths, i = {}, [], [], 0
while i < len(args):
    if args[i] in valued:
        options[args[i]] = args[i + 1]
        i += 2
    else:
        (flags if args[i].startswith("-") else paths).append(args[i])
        i += 1
line = sys.stdin.readline().strip() if options.get("--ed-key-file") == "-" else ""
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({
        "tool": tool, "options": options, "flags": flags,
        "key_arrived": bool(line),
        "key_in_arguments": bool(line) and any(line in a for a in args),
        "key_in_environment": bool(line) and any(line in v for v in os.environ.values()),
        "beside": sorted(p.name for p in Path(paths[0]).iterdir()) if tool == "generate_appcast" else [],
    }) + "\n")
if "echo-key" in modes:  # Sparkle's tools print the key they were given when they cannot decode it
    print("Private key (" + line + ") could not be decoded, going on anyway", file=sys.stderr)
key = feed_fixtures.ThrowawayKey(line)

if tool == "generate_appcast":
    if "generate-fails" in modes:
        print("Skipped LoonInspect-1.2.0-arm64.zip the code signature is not valid")
        print("No usable archives found")
        sys.exit(1)
    (archive,) = Path(paths[0]).glob("*.zip")
    prefix = options["--download-url-prefix"]
    home, _, tag = prefix.rstrip("/").partition("/releases/download/")
    if "generate-warns" in modes:
        print("Warning: SUPublicEDKey in the app %s does not match key EdDSA in the Keychain. "
              "Run generate_keys and update Info.plist to match" % archive)
    # As for a build that carries no update key: the archive and the feed both unsigned.
    Path(options["-o"]).write_bytes(feed_fixtures.feed(
        home[len("https://github.com/"):], tag, os.environ.get("FAKE_BUILD", "10200.7.1"), archive, None,
        url=prefix + archive.name, link=options["--link"], channel=options.get("--channel", ""),
        signed=False, archive_signed=False))
    print("Wrote 1 new update, updated 0 existing updates, and removed 0 old updates in appcast.xml")
elif "--verify" in flags:
    if "verify-rejects" in modes:
        print("error: the signature does not match", file=sys.stderr)
        sys.exit(1)
    target = Path(paths[0]).read_bytes()
    message, signature = (target, paths[1]) if len(paths) == 2 else update_feed.split_feed(target)
    held = signature is not None and update_feed.ed25519_verify(key.public, base64.b64decode(signature), [message])
    sys.exit(0 if held else 1)
elif "-p" in flags:
    if "sign-archive-fails" in modes:
        print("error: the archive could not be read", file=sys.stderr)
        sys.exit(1)
    print(key.signature(Path(paths[0]).read_bytes()))
else:
    if "sign-feed-fails" in modes:
        print("error: the feed could not be written", file=sys.stderr)
        sys.exit(1)
    target = Path(paths[0])
    target.write_bytes(feed_fixtures.sign_feed(update_feed.split_feed(target.read_bytes())[0], key))
'''

# The CryptoKit side of CryptoKitTest and RealSparkleTest. A seed arrives on standard input, never as an argument.
CRYPTOKIT = r'''import CryptoKit
import Foundation

func stop(_ words: String) -> Never {
    FileHandle.standardError.write((words + "\n").data(using: .utf8)!)
    exit(2)
}
func keyOnStandardInput() -> Curve25519.Signing.PrivateKey {
    guard let line = readLine(), let seed = Data(base64Encoded: line),
          let key = try? Curve25519.Signing.PrivateKey(rawRepresentation: seed) else { stop("no seed on standard input") }
    return key
}
let words = Array(CommandLine.arguments.dropFirst())
switch words.first {
case "public" where words.count == 1:
    print(keyOnStandardInput().publicKey.rawRepresentation.base64EncodedString())
case "sign" where words.count == 2:
    guard let message = FileManager.default.contents(atPath: words[1]) else { stop("no such file") }
    guard let signature = try? keyOnStandardInput().signature(for: message) else { stop("could not sign") }
    print(signature.base64EncodedString())
case "verify" where words.count == 4:
    guard let publicKey = Data(base64Encoded: words[1]), let signature = Data(base64Encoded: words[2]),
          let key = try? Curve25519.Signing.PublicKey(rawRepresentation: publicKey),
          let message = FileManager.default.contents(atPath: words[3]) else { stop("not a key, a signature and a file") }
    exit(key.isValidSignature(signature, for: message) ? 0 : 1)
default:
    stop("usage: public | sign <file> | verify <public key> <signature> <file>")
}
'''

_cryptokit = {}


def cryptokit():
    """(the built CryptoKit helper, None), or (None, why there is none). Built once for the run."""
    if not _cryptokit:
        swiftc = shutil.which("swiftc")
        if sys.platform != "darwin" or not swiftc:
            _cryptokit["problem"] = "CryptoKit needs macOS and swiftc, and this machine has not both"
        else:
            scratch = tempfile.mkdtemp(prefix="looninspect-cryptokit.")
            atexit.register(shutil.rmtree, scratch, ignore_errors=True)
            source = Path(scratch) / "edcheck.swift"  # not named after the module it imports
            source.write_text(CRYPTOKIT)
            built = subprocess.run([swiftc, "-O", "-o", str(Path(scratch) / "edcheck"), str(source)],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
            if built.returncode == 0:
                _cryptokit["tool"] = Path(scratch) / "edcheck"
            else:
                _cryptokit["problem"] = "swiftc could not build the CryptoKit helper:\n" + built.stdout[-3000:]
    return _cryptokit.get("tool"), _cryptokit.get("problem")


def committed(name):
    """A value of the committed macos/update-feed.conf, read the way the release scripts read it."""
    return subprocess.run(["bash", str(SCRIPTS / "update-feed-conf.sh"), name], stdout=subprocess.PIPE, text=True,
                          check=True, env={k: v for k, v in os.environ.items() if k != "UPDATE_FEED_CONFIG"}).stdout.strip()


def unavailable(problem):
    """A layer that cannot run here: skipped with its reason, or a failure when the real tools are required."""
    if REQUIRED:
        raise AssertionError(problem + " (LOONINSPECT_REQUIRE_SPARKLE=1, so this is a failure and not a skip)")
    raise unittest.SkipTest(problem)


def check(stage, tag, key, feed, archive, *, feed_url=HOME + "/releases/latest/download/appcast.xml", repository=REPO,
          previous_tag="", previous_feed=""):
    """update_feed.py check, as the release scripts run it. `key` is a public key line."""
    return subprocess.run(
        [sys.executable, "-I", str(CHECKER), "check", "--stage", stage, "--tag", tag, "--repository", repository,
         "--key", key, "--feed-url", feed_url, "--feed", str(feed), "--archive", str(archive),
         "--previous-tag", previous_tag, "--previous-feed", str(previous_feed)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)


class FeedCheckerTest(unittest.TestCase):
    """update_feed.py with no tool beside it."""

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name)
        self.key = ThrowawayKey()
        self.zip = self.root / "LoonInspect-1.2.0-arm64.zip"
        self.zip.write_bytes(b"the zip of 1.2.0")

    def tearDown(self):
        self.scratch.cleanup()

    def feed(self, tag="v1.2.0", build="10200.7.1", **changes):
        path = self.root / "appcast.xml"
        path.write_bytes(feed_fixtures.feed(REPO, tag, build, self.zip, changes.pop("key", self.key), **changes))
        return path

    def assert_refused(self, result, *phrases):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for phrase in phrases:
            self.assertIn(phrase, result.stdout)

    # --- Ed25519 ---------------------------------------------------------------------------

    def test_the_verifier_accepts_rfc_8032s_signatures_and_no_changed_bit(self):
        # RFC 8032 section 7.1, TEST 1 to TEST 3: public key, message, signature. Public values only.
        vectors = [
            ("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
             "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
             "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
            ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
             "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
             "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
            ("fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
             "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
             "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
        ]
        for public, message, signature in vectors:
            public, message, signature = bytes.fromhex(public), bytes.fromhex(message), bytes.fromhex(signature)
            self.assertTrue(update_feed.ed25519_verify(public, signature, [message]))
            self.assertFalse(update_feed.ed25519_verify(public, signature, [message + b"\x00"]))
            for position in (0, 31, 32, 63):
                changed = bytearray(signature)
                changed[position] ^= 1
                self.assertFalse(update_feed.ed25519_verify(public, bytes(changed), [message]), position)
            changed = bytearray(public)
            changed[5] ^= 1
            self.assertFalse(update_feed.ed25519_verify(bytes(changed), signature, [message]))

    def test_the_verifier_refuses_what_is_not_a_signature_at_all(self):
        message = b"a feed"
        signature = self.key.sign(message)
        self.assertTrue(update_feed.ed25519_verify(self.key.public, signature, [message[:2], message[2:]]), "read in pieces")
        # The same signature with the group order added to S: equal as a number mod L, and refused (RFC 8032 section 5.1.7).
        s = int.from_bytes(signature[32:], "little") + update_feed.L
        self.assertFalse(update_feed.ed25519_verify(self.key.public, signature[:32] + s.to_bytes(32, "little"), [message]))
        self.assertFalse(update_feed.ed25519_verify(self.key.public, signature[:63], [message]))
        self.assertFalse(update_feed.ed25519_verify(self.key.public[:31], signature, [message]))
        self.assertFalse(update_feed.ed25519_verify(b"\xff" * 32, signature, [message]), "not a point of the curve")
        self.assertFalse(update_feed.ed25519_verify(ThrowawayKey().public, signature, [message]), "another key")

    # --- how Sparkle delimits what is signed -------------------------------------------------

    def test_the_signed_part_ends_at_the_last_signing_block_and_what_follows_it_is_not_read(self):
        content = b"<rss/>"
        signed = feed_fixtures.sign_feed(content, self.key)
        self.assertEqual(update_feed.split_feed(signed), (content, self.key.signature(content)))
        self.assertEqual(update_feed.split_feed(signed + b"<!-- anything -->\n"), (content, self.key.signature(content)))
        self.assertEqual(update_feed.split_feed(content), (content, None))
        self.assertEqual(update_feed.split_feed(content + b"<!-- sparkle-signatures:\nedSignature: AAAA\n"), (
            content + b"<!-- sparkle-signatures:\nedSignature: AAAA\n", None), "a block that never closes is no block")
        # A second block appended to a signed feed moves the boundary: the first block is now inside what must be signed.
        again = feed_fixtures.sign_feed(signed, ThrowawayKey())
        self.assertEqual(update_feed.split_feed(again)[0], signed)

    def test_a_feed_with_a_second_signing_block_from_another_key_is_refused(self):
        feed = self.feed()
        self.assertEqual(check("draft", "v1.2.0", self.key.public_line, feed, self.zip).returncode, 0)
        feed.write_bytes(feed_fixtures.sign_feed(feed.read_bytes(), ThrowawayKey()))
        self.assert_refused(check("draft", "v1.2.0", self.key.public_line, feed, self.zip),
                            "is not signed by the update key committed in macos/update-feed.conf")

    def test_one_changed_byte_anywhere_in_a_signed_feed_is_refused(self):
        original = self.feed().read_bytes()
        end = original.rindex(b"<!-- sparkle-signatures:")
        for position in (0, original.index(b"10200.7.1"), end - 1, original.index(b"edSignature: ", end) + 20):
            changed = bytearray(original)
            changed[position] ^= 1
            feed = self.root / "changed.xml"
            feed.write_bytes(bytes(changed))
            self.assert_refused(check("published", "v1.2.0", self.key.public_line, feed, self.zip),
                                "is not signed by the update key committed", "Publish the next version from a draft")

    # --- the item ----------------------------------------------------------------------------

    def test_a_feed_that_holds_says_what_it_offers(self):
        result = check("made", "v1.2.0-rc.1", self.key.public_line, self.feed("v1.2.0-rc.1"), self.zip)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), (
            "appcast.xml is signed by the committed update key and offers 1.2.0 (build 10200.7.1) from "
            f"{HOME}/releases/download/v1.2.0-rc.1/LoonInspect-1.2.0-arm64.zip, in the channel 'candidate'. "
            "Its build number is compared with the previous release's when the draft is made."))

    def test_a_feed_that_does_not_describe_its_release_says_which_part(self):
        other = f"{HOME}/releases/download/v1.1.0/LoonInspect-1.1.0-arm64.zip"
        cases = [
            (dict(version="1.1.0"), "it offers version '1.1.0', and v1.2.0 is 1.2.0"),
            (dict(url=other), f"the archive it names is '{other}', and this release's zip is "
                              f"{HOME}/releases/download/v1.2.0/LoonInspect-1.2.0-arm64.zip"),
            (dict(link=HOME + "/releases/tag/v1.1.0"), "the release page it links is"),
            (dict(channel="candidate"), "v1.2.0 is a release and its item is in the channel 'candidate'"),
        ]
        for changes, phrase in cases:
            self.assert_refused(check("draft", "v1.2.0", self.key.public_line, self.feed(**changes), self.zip),
                                "is signed by the committed update key and does not describe this release", phrase,
                                "Nothing was uploaded.", "run macOS release again from main with the same tag")
        self.assert_refused(check("draft", "v1.2.0-rc.1", self.key.public_line, self.feed("v1.2.0-rc.1", channel=""), self.zip),
                            "v1.2.0-rc.1 is a candidate and its item is in no channel, not in the channel 'candidate'",
                            "would be offered to every app that reads the feed")

    def test_the_oldest_macos_the_item_offers_the_update_from_is_the_one_the_app_opens_on(self):
        # #1113: an installed app on a macOS the release does not open on must not be offered it, and one it opens on must.
        self.assertRegex(MINIMUM_SYSTEM, r"^[0-9]+\.[0-9]+$", "the committed Info.plist names the oldest macOS the app opens on")
        major = int(MINIMUM_SYSTEM.split(".")[0])
        older, newer = "%d.0" % (major - 13), "%d.0" % (major + 1)
        cases = [
            (dict(minimum=""), "it names no oldest macOS for the update (sparkle:minimumSystemVersion), so an installed app "
                               f"on any macOS would be offered it, also on one older than {MINIMUM_SYSTEM}, where it does not open"),
            (dict(minimum=older), f"it offers the update from macOS '{older}' (sparkle:minimumSystemVersion), and this "
                                  f"release opens only from macOS {MINIMUM_SYSTEM}, so an installed app on an older macOS "
                                  "would be offered a build that does not open there"),
            (dict(minimum="soon"), "it offers the update from macOS 'soon'"),
            (dict(minimum=newer), f"it says the update needs macOS {newer} (sparkle:minimumSystemVersion), and this release "
                                  f"opens from macOS {MINIMUM_SYSTEM}, so an installed app on macOS {MINIMUM_SYSTEM} would not "
                                  "be offered it"),
        ]
        for changes, phrase in cases:
            for stage, step in (("made", "generate_appcast writes the item's minimum from the LSMinimumSystemVersion of the "
                                         "app in the zip, so that app was not built from this commit's macos/shell/Info.plist"),
                                ("draft", "The feed job checks the same before it hands the feed on"),
                                ("published", "Publish the next version from a draft the workflow makes")):
                self.assert_refused(check(stage, "v1.2.0", self.key.public_line, self.feed(**changes), self.zip),
                                    "is signed by the committed update key and does not describe this release", phrase,
                                    f"(macos/shell/Info.plist says {MINIMUM_SYSTEM}, LSMinimumSystemVersion)", step)
        # The same version written another way is the same version.
        same = check("draft", "v1.2.0", self.key.public_line, self.feed(minimum=MINIMUM_SYSTEM.split(".")[0]), self.zip)
        self.assertEqual(same.returncode, 0, same.stdout + same.stderr)

    def test_an_archive_signature_that_does_not_hold_says_how(self):
        cases = [
            (dict(archive_signed=False), "the signature it gives for LoonInspect-1.2.0-arm64.zip is missing"),
            (dict(archive_key=ThrowawayKey()), "does not verify against that file with the committed key"),
            (dict(length=7), "is for a file of 7 bytes, and the zip is 16"),
        ]
        for changes, phrase in cases:
            self.assert_refused(check("made", "v1.2.0", self.key.public_line, self.feed(**changes), self.zip), phrase,
                                "No feed was handed on, so this run makes no draft.")
        feed = self.feed()
        self.zip.write_bytes(b"the zip of 1.2.O")
        self.assert_refused(check("published", "v1.2.0", self.key.public_line, feed, self.zip),
                            "does not verify against that file with the committed key", "the zip published beside it",
                            "its disk image still installs by hand")

    def test_a_feed_of_more_than_one_release_is_not_read_as_one(self):
        feed = self.feed()
        content = update_feed.split_feed(feed.read_bytes())[0]
        start, end = content.index(b"<item>"), content.index(b"</item>") + len(b"</item>")
        feed.write_bytes(feed_fixtures.sign_feed(content[:end] + content[start:end] + content[end:], self.key))
        self.assert_refused(check("draft", "v1.2.0", self.key.public_line, feed, self.zip),
                            "cannot be read as the feed of one release: it holds 2 items")

    def test_the_committed_key_and_address_are_checked_before_the_feed(self):
        feed = self.feed()
        for line, why in (("AAAA", "decodes to 3 bytes"), ("not base64!", "is not base64"),
                          (base64.b64encode(b"\xff" * 32).decode(), "is not a point of the curve")):
            self.assert_refused(check("draft", "v1.2.0", line, feed, self.zip),
                                "The update key committed in macos/update-feed.conf (SUPublicEDKey) is not an Ed25519 public key",
                                why, "Correct the line in a pull request")
        self.assert_refused(check("published", "v1.2.0", "AAAA", feed, self.zip),
                            "The commit a tag names does not change, so this check cannot pass for v1.2.0")
        self.assert_refused(check("draft", "v1.2.0", self.key.public_line, feed, self.zip, feed_url="https://example.com/appcast.xml"),
                            "The feed address committed in macos/update-feed.conf (SUFeedURL) is 'https://example.com/appcast.xml'",
                            f"serves its feed at {HOME}/releases/latest/download/appcast.xml")

    def test_a_question_that_did_not_reach_an_answer_is_not_a_refusal(self):
        result = check("draft", "v1.2.0", self.key.public_line, self.root / "no-such-feed.xml", self.zip)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("FileNotFoundError", result.stderr)

    # --- the build number, and which release came before -------------------------------------

    def test_the_build_number_must_be_higher_than_the_release_before(self):
        earlier = self.root / "earlier.xml"
        earlier.write_bytes(feed_fixtures.feed(REPO, "v1.1.0", "10100.72.1", self.zip, self.key))

        def compared(build):
            return check("draft", "v1.2.0", self.key.public_line, self.feed(build=build), self.zip,
                         previous_tag="v1.1.0", previous_feed=earlier)

        higher = compared("10100.100.1")  # 100 > 72 as numbers, though not as text
        self.assertEqual(higher.returncode, 0, higher.stdout + higher.stderr)
        self.assertIn("Its build number is higher than v1.1.0's, 10100.72.1.", higher.stdout)
        # The same number, a lower run, a build made by hand (0 where the run number goes), and a shorter number.
        for build in ("10100.72.1", "10100.9.1", "10100.0.202612052122", "10100.72"):
            self.assert_refused(compared(build), f"offers build {build}, and the feed of v1.1.0, the release before it, "
                                "offers build 10100.72.1, which is not lower", "a Mac on v1.1.0 would not be offered v1.2.0",
                                "Build v1.2.0 with the workflow: run macOS release again from main with the same tag")

    def test_no_earlier_feed_and_an_unreadable_earlier_feed_are_said_and_not_refused(self):
        none = check("draft", "v1.2.0", self.key.public_line, self.feed(), self.zip)
        self.assertIn("No earlier release carries a feed, so there was no build number for this one to be higher than.", none.stdout)
        earlier = self.root / "earlier.xml"
        earlier.write_text("<rss><channel></channel></rss>")
        unread = check("draft", "v1.2.0", self.key.public_line, self.feed(), self.zip, previous_tag="v1.1.0", previous_feed=earlier)
        self.assertEqual(unread.returncode, 0, unread.stdout + unread.stderr)
        self.assertIn("The feed of v1.1.0, the release before it, could not be read for a build number (it holds 0 items", unread.stdout)

    def test_the_release_before_is_the_one_below_in_version_order(self):
        tags = "v1.10.0 v1.2.0 v1.2.0-rc.10 v1.2.0-rc.2 v1.1.9 latest v1.2.1 v0.9.0\n"

        def before(tag):
            result = subprocess.run([sys.executable, "-I", str(CHECKER), "previous", "--tag", tag], input=tags,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
            return result.stdout.strip()

        self.assertEqual(before("v1.2.0"), "v1.2.0-rc.10")
        self.assertEqual(before("v1.2.0-rc.10"), "v1.2.0-rc.2")
        self.assertEqual(before("v1.2.0-rc.2"), "v1.1.9")
        self.assertEqual(before("v1.2.1"), "v1.2.0")
        self.assertEqual(before("v2.0.0"), "v1.10.0")
        self.assertEqual(before("v0.9.0"), "")

    # --- writing the archive's signature into a feed -----------------------------------------

    def add(self, feed, signature):
        return subprocess.run([sys.executable, "-I", str(CHECKER), "add-archive-signature", "--feed", str(feed),
                               "--signature", signature], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)

    def test_the_archives_signature_is_written_onto_the_one_enclosure(self):
        signature = self.key.signature(self.zip.read_bytes())
        for closing in ("></enclosure>", "/>", " />"):
            feed = self.root / "appcast.xml"
            unsigned = feed_fixtures.feed(REPO, "v1.2.0", "10200.7.1", self.zip, None, signed=False, archive_signed=False)
            feed.write_bytes(unsigned.replace(b"></enclosure>", closing.encode()))
            self.assertEqual(self.add(feed, signature).returncode, 0)
            self.assertEqual(update_feed.read_item(feed.read_bytes())["signature"], signature, closing)
            written = feed.read_bytes()
            again = self.add(feed, signature)  # a build that carries the key: generate_appcast wrote the same signature itself
            self.assertEqual((again.returncode, feed.read_bytes()), (0, written))
            self.assertIn("already in the feed", again.stdout)
            self.assert_refused(self.add(feed, ThrowawayKey().signature(b"another")), "two different signatures for the same archive")
        self.assert_refused(self.add(feed, "AAAA"), "is not an Ed25519 signature")
        feed.write_bytes(b"<rss><channel><item></item></channel></rss>")
        self.assert_refused(self.add(feed, signature), "names 0 archives (enclosure)")


class MakeAppcastTest(unittest.TestCase):
    """make-appcast.sh, with stand-ins for Sparkle's two tools."""

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name).resolve()
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        for tool in ("generate_appcast", "sign_update"):
            (fake_bin / tool).write_text(FAKE_TOOL)
            (fake_bin / tool).chmod(0o755)
        for name in ("home", "tmp"):
            (self.root / name).mkdir()
        self.key = ThrowawayKey()
        self.assets = feed_fixtures.built_files(self.root / "assets", "1.2.0")
        self.zip = self.assets / "LoonInspect-1.2.0-arm64.zip"
        self.log = self.root / "calls.jsonl"
        self.env = {
            **os.environ,
            "GITHUB_REPOSITORY": REPO,
            "ASSETS": str(self.assets),
            "SPARKLE_BIN": str(fake_bin),
            "UPDATE_FEED_CONFIG": str(feed_fixtures.settings(self.root, REPO, self.key.public_line)),
            "HOME": str(self.root / "home"),  # where the script clears generate_appcast's cache
            "TMPDIR": str(self.root / "tmp"),
            "FAKE_LOG": str(self.log),
            "FAKE_FIXTURES": str(Path(__file__).resolve().parent),
        }

    def tearDown(self):
        self.scratch.cleanup()

    def make(self, tag="v1.2.0", *, key=None, mode="", **env):
        line = self.key.private_line if key is None else key
        return subprocess.run(
            ["bash", str(SCRIPT)], input=line + "\n" if line else "", env={**self.env, "TAG": tag, "FAKE_MODE": mode, **env},
            cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def assert_key_nowhere(self, result, line=None):
        """Not in what the script printed, and in no file it or the tools left: as text, or as the 32 bytes it encodes."""
        line = line or self.key.private_line
        self.assertNotIn(line, result.stdout)
        needles = [line.encode()]
        try:
            needles.append(base64.b64decode(line, validate=True))
        except ValueError:
            pass
        for path in self.root.rglob("*"):
            if path.is_file():
                for needle in needles:
                    self.assertNotIn(needle, path.read_bytes(), f"the signing key is in {path}")

    def assert_refused(self, result, *phrases, line=None):
        self.assertEqual(result.returncode, 1, result.stdout)
        errors = [line for line in result.stdout.splitlines() if line.startswith("::error::")]
        self.assertEqual(len(errors), 1, result.stdout)
        for phrase in phrases:
            self.assertIn(phrase, errors[0])
        self.assertFalse((self.assets / "appcast.xml").exists(), "a refusal hands no feed on")
        self.assertEqual(list((self.root / "tmp").glob("looninspect-appcast.*")), [], "the scratch directory is removed")
        self.assert_key_nowhere(result, line)

    # --- a feed ------------------------------------------------------------------------------

    def test_a_release_gets_a_feed_whose_two_signatures_hold_and_the_key_is_left_nowhere(self):
        result = self.make("v1.2.0", key=self.key.private_line + "\r")  # as a secret pasted with its line ending
        self.assertEqual(result.returncode, 0, result.stdout)
        content, signature = update_feed.split_feed((self.assets / "appcast.xml").read_bytes())
        self.assertTrue(update_feed.ed25519_verify(self.key.public, base64.b64decode(signature), [content]))
        item = update_feed.read_item(content)
        self.assertEqual(item["url"], f"{HOME}/releases/download/v1.2.0/LoonInspect-1.2.0-arm64.zip")
        self.assertEqual(item["link"], f"{HOME}/releases/tag/v1.2.0")
        self.assertEqual((item["version"], item["build"], item["channel"]), ("1.2.0", "10200.7.1", ""))
        self.assertTrue(update_feed.ed25519_verify(self.key.public, base64.b64decode(item["signature"]), [self.zip.read_bytes()]))

        calls = self.calls()
        self.assertEqual([(call["tool"], call["flags"]) for call in calls], [
            ("generate_appcast", []), ("sign_update", ["-p"]), ("sign_update", []),
            ("sign_update", ["--verify"]), ("sign_update", ["--verify"])])
        self.assertEqual(calls[0]["options"], {
            "--ed-key-file": "-", "--maximum-deltas": "0", "-o": calls[0]["options"]["-o"],
            "--download-url-prefix": f"{HOME}/releases/download/v1.2.0/", "--link": f"{HOME}/releases/tag/v1.2.0"})
        self.assertEqual(calls[0]["beside"], ["LoonInspect-1.2.0-arm64.zip"], "the zip alone: never the disk image")
        for call in calls:
            self.assertEqual((call["key_arrived"], call["key_in_arguments"], call["key_in_environment"]), (True, False, False), call)

        (notice,) = [line for line in result.stdout.splitlines() if line.startswith("::notice::")]
        self.assertIn("appcast.xml is made for v1.2.0", notice)
        self.assertIn("Sparkle's sign_update --verify accepts the feed and the archive's signature", notice)
        self.assertIn("offers 1.2.0 (build 10200.7.1)", notice)
        self.assertEqual(list((self.root / "tmp").glob("looninspect-appcast.*")), [], "the scratch directory is removed")
        self.assert_key_nowhere(result)

    def test_a_candidate_goes_in_the_candidate_channel(self):
        result = self.make("v1.2.0-rc.1")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.calls()[0]["options"]["--channel"], "candidate")
        item = update_feed.read_item(update_feed.split_feed((self.assets / "appcast.xml").read_bytes())[0])
        self.assertEqual(item["channel"], "candidate")
        self.assertEqual(item["url"], f"{HOME}/releases/download/v1.2.0-rc.1/LoonInspect-1.2.0-arm64.zip")
        self.assertIn("in the channel 'candidate'", result.stdout)

    def test_a_key_a_tool_prints_is_struck_from_the_log(self):
        result = self.make(mode="echo-key")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout.count("Private key ((the signing key, not shown)) could not be decoded"), 5, "every tool's lines")
        self.assert_key_nowhere(result)

    # --- before the key exists ---------------------------------------------------------------

    def test_with_no_key_committed_no_feed_is_made_and_no_tool_is_run(self):
        (self.assets / "appcast.xml").write_text("left by an earlier run")
        result = self.make(UPDATE_FEED_CONFIG=str(feed_fixtures.settings(self.root / "home", REPO, "")))
        self.assert_refused(result, "No update key is committed (macos/update-feed.conf, SUPublicEDKey is empty)",
                            "a release owes no feed, and macOS release skips this job",
                            "follow macos/README.md, The update feed's key; the public key is committed last")
        self.assertEqual(self.calls(), [])

    def test_the_committed_settings_name_a_public_key_and_the_ruled_address(self):
        self.assertEqual(committed("SUFeedURL"), "https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml")
        key = committed("SUPublicEDKey")
        # Committed for 1.6.0. Emptied, every later build would lose Check for Updates… and no release would owe a feed,
        # so installed apps would stop being offered updates without anything failing.
        self.assertTrue(key, "macos/update-feed.conf has an empty SUPublicEDKey= line: restore the key (macos/README.md, The update feed's key)")
        self.assertEqual(len(base64.b64decode(key, validate=True)), 32, "a public key, and nothing else")
        self.assertIsNotNone(update_feed.point_decode(base64.b64decode(key)), "a point on Ed25519's curve")

    def test_settings_that_are_missing_are_a_fault_and_say_what_to_restore(self):
        result = self.make(UPDATE_FEED_CONFIG=str(self.root / "no-such.conf"))
        self.assert_refused(result, "update-feed-conf: there is no", "Restore macos/update-feed.conf from main",
                            "No update feed was made.")

    # --- the key -----------------------------------------------------------------------------

    def test_a_missing_secret_names_the_secret_and_its_environment(self):
        for nothing in ("", "   "):
            result = self.make(key=nothing)
            self.assert_refused(result, "No update signing key arrived on standard input", SECRET,
                                "the secret is missing or empty, or this run created the environment because it did not exist",
                                "Create the environment and store the secret (macos/README.md, The update feed's key)",
                                "then run macOS release again from main")
            self.assertEqual(self.calls(), [])

    def test_what_is_not_a_key_is_refused_before_any_tool_sees_it_and_is_not_shown(self):
        for line in ("a-pass-phrase-and-not-a-key", self.key.private_line[:-4], self.key.private_line + "AAAA",
                     base64.b64encode(self.key.seed + self.key.public).decode()):
            result = self.make(key=line)
            self.assert_refused(result, "What arrived on standard input is not a Sparkle signing key",
                                f"what arrived is {len(line)} characters", "It was not shown or kept",
                                f"Store the exported line again in {SECRET}", line=line)
            self.assertEqual(self.calls(), [])

    def test_a_key_typed_at_a_terminal_is_not_read(self):
        try:
            controller, terminal = pty.openpty()
        except OSError as error:
            self.skipTest(f"this machine gives no pseudo-terminal ({error})")
        try:
            result = subprocess.run(["bash", str(SCRIPT)], stdin=terminal, env={**self.env, "TAG": "v1.2.0"}, cwd=self.root,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
        finally:
            os.close(controller)
            os.close(terminal)
        self.assert_refused(result, "standard input here is a terminal, where typing it would show it", "Pipe it in from where it is kept")

    def test_a_secret_that_is_not_the_committed_keys_pair_is_refused_and_says_how_to_tell_which_is_wrong(self):
        other = ThrowawayKey()
        result = self.make(key=other.private_line)
        self.assert_refused(
            result, "The update feed just made for v1.2.0 is not signed by the update key committed in macos/update-feed.conf",
            f"It was signed a moment ago with {SECRET}, so that secret is not the private half of the committed key",
            "No feed was handed on, so this run makes no draft.", "generate_keys -p prints its public half",
            "store the private half in the secret again; if it is not, a pull request corrects the line",
            "Then run macOS release again from main with the same tag", line=other.private_line)
        self.assertEqual(len(self.calls()), 5, "Sparkle's own check passes, since it is given the same key: only the committed key tells")

    # --- the files ---------------------------------------------------------------------------

    def test_a_tag_for_another_version_than_the_zip_is_refused(self):
        self.assert_refused(self.make("v1.3.0"), "There is no LoonInspect-1.3.0-arm64.zip in",
                            "check that v1.3.0 is the version this commit builds")
        self.assert_refused(self.make("latest"), "'latest' is not a version tag", "Set TAG to the release the feed is for")
        self.assertEqual(self.calls(), [])

    def test_a_zip_that_cannot_be_shown_to_be_the_notarized_one_is_not_signed(self):
        sums = self.assets / "SHA256SUMS"
        listed = sums.read_text()
        sums.write_text(listed.splitlines()[0] + "\n")  # the disk image only
        self.assert_refused(self.make(), "has no SHA256SUMS that lists LoonInspect-1.2.0-arm64.zip",
                            "check that all of the notarize job's files reached this job")
        sums.unlink()
        self.assert_refused(self.make(), "has no SHA256SUMS that lists LoonInspect-1.2.0-arm64.zip")
        sums.write_text(listed)
        self.zip.write_bytes(b"not the zip that was notarized")
        result = self.make()
        self.assert_refused(result, "do not match their SHA256SUMS", "this is not the zip that was notarized",
                            "Run macOS release again from main")
        self.assertIn("LoonInspect-1.2.0-arm64.zip: FAILED", result.stdout)
        self.assertEqual(self.calls(), [])

    # --- the tools ---------------------------------------------------------------------------

    def test_tools_that_are_not_where_the_pinned_release_keeps_them_are_named(self):
        (Path(self.env["SPARKLE_BIN"]) / "sign_update").unlink()
        self.assert_refused(self.make(), "There is no sign_update in", "needs the path in macos/scripts/make-appcast.sh changed")

    def test_each_tool_that_fails_is_named_with_its_lines_and_hands_no_feed_on(self):
        cases = [
            ("generate-fails", "No usable archives found", "Sparkle's generate_appcast wrote no feed for LoonInspect-1.2.0-arm64.zip (it exited 1)",
             "codesign --verify --strict --deep"),
            ("sign-archive-fails", "the archive could not be read", "Sparkle's sign_update did not sign LoonInspect-1.2.0-arm64.zip (it exited 1)",
             "Run macOS release again from main"),
            ("sign-feed-fails", "the feed could not be written", "Sparkle's sign_update did not sign the feed (it exited 1)",
             "Run macOS release again from main"),
            ("verify-rejects", "the signature does not match", "Sparkle's own sign_update --verify does not accept the signature just made for the feed",
             "report the lines (docs/troubleshooting.md §8)"),
        ]
        for mode, said, *phrases in cases:
            result = self.make(mode=mode)
            self.assert_refused(result, *phrases, "No update feed was handed on.")
            self.assertIn(said, result.stdout, "the tool's own lines are in the log")

    def test_a_build_that_carries_another_update_key_is_refused(self):
        result = self.make(mode="generate-warns")
        self.assert_refused(result, "carries an update key (SUPublicEDKey in its Info.plist) that is not the public half of the key this feed is signed with",
                            "An installed copy of this build would refuse every update signed with this key",
                            "generate_keys -p prints the public half, which says which of the two is wrong")


class CryptoKitTest(unittest.TestCase):
    """The checker's Ed25519, and the tests' signer, against Apple's."""

    @classmethod
    def setUpClass(cls):
        cls.tool, problem = cryptokit()
        if problem:
            unavailable(problem)

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.message = Path(self.scratch.name) / "message"
        self.message.write_bytes(os.urandom(4097))
        self.key = ThrowawayKey()

    def tearDown(self):
        self.scratch.cleanup()

    def cryptokit(self, *words, seed=None):
        return subprocess.run([str(self.tool), *words], input=(seed or "") + "\n", stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, check=False)

    def test_the_tests_key_is_the_key_cryptokit_makes_from_the_same_seed(self):
        self.assertEqual(self.cryptokit("public", seed=self.key.private_line).stdout.strip(), self.key.public_line)

    def test_what_cryptokit_signs_the_checker_accepts_and_no_changed_byte(self):
        signature = base64.b64decode(self.cryptokit("sign", str(self.message), seed=self.key.private_line).stdout.strip())
        message = self.message.read_bytes()
        self.assertTrue(update_feed.ed25519_verify(self.key.public, signature, [message]))
        self.assertFalse(update_feed.ed25519_verify(self.key.public, signature, [message[:-1] + bytes([message[-1] ^ 1])]))
        self.assertFalse(update_feed.ed25519_verify(self.key.public, signature[:5] + bytes([signature[5] ^ 1]) + signature[6:], [message]))
        self.assertFalse(update_feed.ed25519_verify(ThrowawayKey().public, signature, [message]))

    def test_what_the_tests_sign_cryptokit_accepts_and_no_changed_byte(self):
        signature = self.key.signature(self.message.read_bytes())
        self.assertEqual(self.cryptokit("verify", self.key.public_line, signature, str(self.message)).returncode, 0)
        self.assertEqual(self.cryptokit("verify", ThrowawayKey().public_line, signature, str(self.message)).returncode, 1)
        self.message.write_bytes(self.message.read_bytes() + b"\x00")
        self.assertEqual(self.cryptokit("verify", self.key.public_line, signature, str(self.message)).returncode, 1)


class RealSparkleTest(unittest.TestCase):
    """make-appcast.sh with the generate_appcast and sign_update of the Sparkle release this repository pins."""

    @classmethod
    def setUpClass(cls):
        if sys.platform != "darwin":
            unavailable("Sparkle's tools run on macOS only")
        if not all(os.access(PINNED / tool, os.X_OK) for tool in ("generate_appcast", "sign_update")):
            unavailable(f"Sparkle's tools are not in {PINNED}. Any build fetches them (SIGN_IDENTITY=- macos/scripts/build-app.sh), "
                        "and so does swift package --package-path macos/shell --scratch-path macos/build/swift resolve")
        cls.cryptokit, problem = cryptokit()
        if problem and REQUIRED:
            unavailable(problem)

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name).resolve()
        (self.root / "tmp").mkdir()
        self.key = ThrowawayKey()
        self.conf = feed_fixtures.settings(self.root, REPO, self.key.public_line)

    def tearDown(self):
        self.scratch.cleanup()

    def assets_for(self, app, version):
        """What notarize.sh leaves for `app`: its zip (ditto, with the bundle as the zip's one top entry), a disk image, their sums."""
        assets = self.root / "assets"
        assets.mkdir()
        self.zip = assets / f"LoonInspect-{version}-arm64.zip"
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(self.zip)], check=True)
        (assets / f"LoonInspect-{version}-arm64.dmg").write_bytes(b"a disk image the feed job must never read")
        (assets / "SHA256SUMS").write_text("".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in sorted(assets.iterdir())))
        self.cache = Path.home() / "Library/Caches/Sparkle_generate_appcast" / hashlib.sha256(self.zip.read_bytes()).hexdigest()
        return assets

    def small_app(self, version="1.2.0", build="10200.7.1", **keys):
        """A bundle with nothing to run in it: generate_appcast reads its Info.plist, and checks a code signature only where there is one."""
        app = self.root / "stage/LoonInspect.app"
        (app / "Contents/Resources").mkdir(parents=True)
        with open(app / "Contents/Info.plist", "wb") as handle:
            plistlib.dump({"CFBundleIdentifier": "io.loonsec.looninspect.feed-test", "CFBundleName": "LoonInspect",
                           "CFBundlePackageType": "APPL", "CFBundleShortVersionString": version, "CFBundleVersion": build,
                           "LSMinimumSystemVersion": MINIMUM_SYSTEM, **keys}, handle)
        (app / "Contents/Resources/note.txt").write_text("This bundle holds nothing to run.\n")
        return self.assets_for(app, version)

    def make(self, assets, tag, *, key=None, pinned=True):
        env = {**os.environ, "TAG": tag, "GITHUB_REPOSITORY": REPO, "ASSETS": str(assets), "UPDATE_FEED_CONFIG": str(self.conf),
               "TMPDIR": str(self.root / "tmp")}
        env.pop("SPARKLE_BIN", None)
        if pinned:  # the tools already fetched; without it the script asks SwiftPM for them, as the workflow's job does
            env["SPARKLE_BIN"] = str(PINNED)
        return subprocess.run(["bash", str(SCRIPT)], input=(key or self.key).private_line + "\n", env=env, cwd=self.root,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)

    def sparkle_accepts(self, feed, key=None):
        """Sparkle's own check of a signed feed. It needs the private key: sign_update has no other way to verify."""
        return subprocess.run([str(PINNED / "sign_update"), "--verify", "--ed-key-file", "-", str(feed)],
                              input=(key or self.key).private_line + "\n", cwd=self.root, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, check=False).returncode == 0

    def cryptokit_accepts(self, signature, message):
        if not self.cryptokit:
            return None
        path = self.root / "signed-part"
        path.write_bytes(message)
        return subprocess.run([str(self.cryptokit), "verify", self.key.public_line, signature, str(path)], input="\n",
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False).returncode == 0

    def assert_made(self, result, assets, tag, build):
        self.assertEqual(result.returncode, 0, result.stdout)
        feed = assets / "appcast.xml"
        data = feed.read_bytes()
        content, signature = update_feed.split_feed(data)
        item = update_feed.read_item(content)
        version = tag[1:].split("-")[0]
        self.assertEqual(item["url"], f"{HOME}/releases/download/{tag}/LoonInspect-{version}-arm64.zip")
        self.assertEqual(item["link"], f"{HOME}/releases/tag/{tag}")
        self.assertEqual((item["version"], item["build"], item["channel"]), (version, build, "candidate" if "-" in tag else ""))
        # generate_appcast took the oldest macOS from the bundle's LSMinimumSystemVersion, the one the app opens on (#1113).
        self.assertEqual(item["minimum"], MINIMUM_SYSTEM)
        self.assertEqual(item["length"], str(self.zip.stat().st_size))
        # Three verifiers, one answer: Sparkle's own tool, the release scripts' checker, and CryptoKit.
        self.assertTrue(self.sparkle_accepts(feed))
        self.assertEqual(check("draft", tag, self.key.public_line, feed, self.zip).returncode, 0)
        self.assertIn(self.cryptokit_accepts(signature, content), (True, None))
        self.assertIn(self.cryptokit_accepts(item["signature"], self.zip.read_bytes()), (True, None))
        # Left behind: the feed, and nothing else. Not the key, not the scratch directory, not what generate_appcast unpacked.
        self.assertNotIn(self.key.private_line, result.stdout)
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(self.key.private_line.encode(), path.read_bytes(), f"the signing key is in {path}")
                self.assertNotIn(self.key.seed, path.read_bytes(), f"the signing key is in {path}")
        # SwiftPM keeps lock files of its own in TMPDIR when the script asks it for the tools; the script's directory is gone.
        self.assertEqual(list((self.root / "tmp").glob("looninspect-appcast.*")), [])
        self.assertFalse(self.cache.exists(), f"generate_appcast's unpacked copy was left in {self.cache}")
        return data, content, signature

    def assert_refused(self, result, assets, *phrases):
        self.assertEqual(result.returncode, 1, result.stdout)
        for phrase in phrases:
            self.assertIn(phrase, result.stdout)
        self.assertFalse((assets / "appcast.xml").exists(), "a refusal hands no feed on")
        self.assertNotIn(self.key.private_line, result.stdout)
        self.assertFalse(self.cache.exists(), f"generate_appcast's unpacked copy was left in {self.cache}")

    def test_a_feed_the_real_tools_sign_is_accepted_three_ways_and_one_changed_byte_is_refused_three_ways(self):
        assets = self.small_app()
        data, content, signature = self.assert_made(self.make(assets, "v1.2.0"), assets, "v1.2.0", "10200.7.1")
        self.assertIn(b"<!-- sparkle-sign-warning:", data, "sign_update marks a feed it signed")
        self.assertTrue(data.endswith(b"-->\n"), "and the signature is the last thing in it")

        changed = bytearray(data)
        changed[data.index(b"10200.7.1") + 4] ^= 1  # another build number, inside what was signed
        feed = self.root / "changed.xml"
        feed.write_bytes(bytes(changed))
        self.assertFalse(self.sparkle_accepts(feed))
        refusal = check("draft", "v1.2.0", self.key.public_line, feed, self.zip)
        self.assertEqual(refusal.returncode, 1, refusal.stdout + refusal.stderr)
        self.assertIn("is not signed by the update key committed in macos/update-feed.conf", refusal.stdout)
        self.assertIn(self.cryptokit_accepts(signature, update_feed.split_feed(bytes(changed))[0]), (False, None))

        self.zip.write_bytes(self.zip.read_bytes()[:-1] + b"\x01")  # and one byte of the archive
        refusal = check("draft", "v1.2.0", self.key.public_line, assets / "appcast.xml", self.zip)
        self.assertEqual(refusal.returncode, 1, refusal.stdout + refusal.stderr)
        self.assertIn("does not verify against that file with the committed key", refusal.stdout)

    def test_a_candidate_is_put_in_the_candidate_channel_by_the_real_tool(self):
        assets = self.small_app()
        self.assert_made(self.make(assets, "v1.2.0-rc.1"), assets, "v1.2.0-rc.1", "10200.7.1")

    def test_a_build_that_already_carries_the_key_and_asks_for_a_signed_feed_gets_the_same_feed(self):
        # What #1087 builds: generate_appcast then signs the archive and the feed itself, and this script signs both again.
        assets = self.small_app(SUPublicEDKey=self.key.public_line, SURequireSignedFeed=True,
                                SUFeedURL=HOME + "/releases/latest/download/appcast.xml")
        self.assert_made(self.make(assets, "v1.2.0"), assets, "v1.2.0", "10200.7.1")

    def test_a_bundle_that_opens_on_another_macos_gets_no_feed_from_the_real_tools(self):
        # The real generate_appcast writes the bundle's own LSMinimumSystemVersion into the item, and the check refuses it
        # when it is not the committed one: a zip built from another commit's Info.plist is not this release's (#1113).
        assets = self.small_app(LSMinimumSystemVersion="13.0")
        self.assert_refused(self.make(assets, "v1.2.0"), assets,
                            "it offers the update from macOS '13.0' (sparkle:minimumSystemVersion)",
                            "generate_appcast writes the item's minimum from the LSMinimumSystemVersion of the app in the zip")

    def test_a_build_that_carries_another_key_is_refused_on_the_real_tools_warning(self):
        assets = self.small_app(SUPublicEDKey=ThrowawayKey().public_line)
        self.assert_refused(self.make(assets, "v1.2.0"), assets, "Warning: SUPublicEDKey in the app",
                            "carries an update key (SUPublicEDKey in its Info.plist) that is not the public half of the key this feed is signed with")

    def test_a_secret_that_is_not_the_committed_keys_pair_is_refused_after_the_real_tools_accept_it(self):
        assets = self.small_app()
        other = ThrowawayKey()
        result = self.make(assets, "v1.2.0", key=other)
        self.assert_refused(result, assets, "is not signed by the update key committed in macos/update-feed.conf",
                            "that secret is not the private half of the committed key")
        self.assertNotIn(other.private_line, result.stdout)

    @unittest.skipUnless(BUILT_APP, "LOONINSPECT_BUILT_APP names no built LoonInspect.app")
    def test_the_app_a_build_just_made_is_held_to_the_key_it_carries(self):
        app = Path(BUILT_APP) if Path(BUILT_APP).is_absolute() else MACOS.parent / BUILT_APP
        self.assertTrue((app / "Contents/Info.plist").is_file(), f"LOONINSPECT_BUILT_APP names {app}, and no app is there")
        with open(app / "Contents/Info.plist", "rb") as handle:
            info = plistlib.load(handle)
        version, build = info["CFBundleShortVersionString"], info["CFBundleVersion"]
        assets = self.assets_for(app, version)
        tag = f"v{version}-rc.1"
        carried = info.get("SUPublicEDKey", "")
        if not carried:
            # A build from a commit with no key (before 1.6.0): a feed signed with a throwaway key is made from its zip.
            # No SPARKLE_BIN: the script brings the pinned tools itself, as the workflow's feed job does.
            self.assert_made(self.make(assets, tag, pinned=False), assets, tag, build)
            return
        # From 1.6.0 a build carries the committed key, whose private half only the release's feed job holds. So here the
        # build must carry exactly the committed values, and a feed signed with any other key must be refused for it,
        # after the script has brought the pinned tools itself. A candidate's run proves the feed the real key signs.
        self.assertEqual(carried, committed("SUPublicEDKey"),
                         f"{app} carries an update key that is not the committed one: was it built with UPDATE_FEED_CONFIG set?")
        self.assertEqual(info.get("SUFeedURL"), committed("SUFeedURL"))
        self.assertIs(info.get("SURequireSignedFeed"), True)
        self.assert_refused(self.make(assets, tag, pinned=False), assets, "Warning: SUPublicEDKey in the app",
                            "carries an update key (SUPublicEDKey in its Info.plist) that is not the public half of the key this feed is signed with")


if __name__ == "__main__":
    unittest.main()

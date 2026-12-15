"""Throwaway update keys and feeds for the Mac release tests (#1074).

Nothing here is a real key and nothing here is kept: a ThrowawayKey is made from the system's
random source inside one test and is gone when the test ends. The signing below exists only so a
test can stand where Sparkle's tools stand; the release scripts never sign with it, and
macos/scripts/update_feed.py, which they do use, only verifies. test_make_appcast.py holds both
against CryptoKit and against Sparkle's own generate_appcast and sign_update.
"""

import base64
import hashlib
import importlib.util
import os
from pathlib import Path

MACOS = Path(__file__).resolve().parents[1]
SCRIPTS = MACOS / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


update_feed = _load("update_feed")
# The oldest macOS the app runs on, as the committed macos/shell/Info.plist says it: what a feed's item must offer the
# update from (#1113), and what Sparkle's generate_appcast writes there from a bundle that says the same.
MINIMUM_SYSTEM = update_feed.committed_minimum()[0]


class ThrowawayKey:
    """An Ed25519 key that lives for one test. `private_line` is what `generate_keys -x` writes.

    Given a `private_line`, it is the key that line names: how the tests' stand-ins for Sparkle's
    tools become the key they were handed on standard input.
    """

    def __init__(self, private_line=None):
        self.seed = os.urandom(32) if private_line is None else base64.b64decode(private_line, validate=True)
        if len(self.seed) != 32:
            raise ValueError("a Sparkle signing key is the base64 of 32 bytes")
        digest = hashlib.sha512(self.seed).digest()
        scalar = int.from_bytes(digest[:32], "little")
        self._scalar = (scalar & ((1 << 254) - 8)) | (1 << 254)
        self._prefix = digest[32:]
        self.public = update_feed.point_encode(update_feed.point_mul(self._scalar, update_feed.BASE))
        self.private_line = base64.b64encode(self.seed).decode()
        self.public_line = base64.b64encode(self.public).decode()

    def sign(self, message):
        """The RFC 8032 signature of `message`, as 64 bytes."""
        def number(data):
            return int.from_bytes(hashlib.sha512(data).digest(), "little") % update_feed.L

        r = number(self._prefix + message)
        first = update_feed.point_encode(update_feed.point_mul(r, update_feed.BASE))
        s = (r + number(first + self.public + message) * self._scalar) % update_feed.L
        return first + s.to_bytes(32, "little")

    def signature(self, message):
        return base64.b64encode(self.sign(message)).decode()


def sign_feed(content, key):
    """`content` with the block Sparkle's sign_update appends: the signature of everything before it."""
    return content + ("<!-- sparkle-signatures:\nedSignature: %s\nlength: %d\n-->\n" % (key.signature(content), len(content))).encode()


def feed(repository, tag, build, archive, key, *, version=None, url=None, link=None, channel=None, archive_key=None,
         length=None, signed=True, archive_signed=True, minimum=None):
    """A feed for `tag` as make-appcast.sh leaves one, in the shape Sparkle 2.10.1's tools write.

    Everything a test may want wrong is an argument: the archive's address, the release page, the
    channel (None: 'candidate' for a tag with a suffix, none for a release; '' forces none), the
    key the archive is signed with, the length the item states, the oldest macOS it offers the
    update from (None: the committed Info.plist's; '' leaves the element out), and whether the feed
    and the archive are signed at all. With neither signed it is what generate_appcast writes for a
    build that carries no update key, and `key` may be None.
    """
    archive = Path(archive)
    version = version or tag[1:].split("-")[0]
    home = "https://github.com/%s" % repository
    if channel is None:
        channel = "candidate" if "-" in tag else ""
    item = [
        "<title>%s</title>" % version,
        "<pubDate>Sat, 05 Dec 2026 15:34:19 -0600</pubDate>",
        "<link>%s</link>" % (link or "%s/releases/tag/%s" % (home, tag)),
    ]
    if channel:
        item.append("<sparkle:channel>%s</sparkle:channel>" % channel)
    item += [
        "<sparkle:version>%s</sparkle:version>" % build,
        "<sparkle:shortVersionString>%s</sparkle:shortVersionString>" % version,
    ]
    if minimum is None:
        minimum = MINIMUM_SYSTEM
    if minimum:
        item.append("<sparkle:minimumSystemVersion>%s</sparkle:minimumSystemVersion>" % minimum)
    item += [
        "<sparkle:hardwareRequirements>arm64</sparkle:hardwareRequirements>",
        '<enclosure url="%s" length="%s" type="application/octet-stream"%s></enclosure>' % (
            url or "%s/releases/download/%s/%s" % (home, tag, archive.name),
            archive.stat().st_size if length is None else length,
            ' sparkle:edSignature="%s"' % (archive_key or key).signature(archive.read_bytes()) if archive_signed else ""),
    ]
    warning = ("<!-- sparkle-sign-warning:\nIMPORTANT: This file was signed by Sparkle. Any modifications to this file "
               "requires re-signing this file with generate_appcast or sign_update! The signed signature will be embedded "
               "at the end of this file.\n-->") if signed else ""
    content = (
        '<?xml version="1.0" standalone="yes"?>' + warning
        + '<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" version="2.0">\n'
        + "    <channel>\n        <title>LoonInspect</title>\n        <item>\n"
        + "".join("            %s\n" % line for line in item)
        + "        </item>\n    </channel>\n</rss>"
    ).encode()
    return sign_feed(content, key) if signed else content


def built_files(directory, version, zip_bytes=None):
    """The three files macos/scripts/notarize.sh leaves for `version`, in a new `directory`."""
    directory = Path(directory)
    directory.mkdir()
    lines = []
    for suffix in ("dmg", "zip"):
        name = "LoonInspect-%s-arm64.%s" % (version, suffix)
        data = zip_bytes if suffix == "zip" and zip_bytes is not None else ("the %s of %s" % (suffix, version)).encode()
        (directory / name).write_bytes(data)
        lines.append("%s  %s\n" % (hashlib.sha256(data).hexdigest(), name))
    (directory / "SHA256SUMS").write_text("".join(lines))
    return directory


def settings(directory, repository, public_line):
    """A stand-in for macos/update-feed.conf: the feed address of `repository`, and a key or none."""
    path = Path(directory) / "update-feed.conf"
    path.write_text("# a test's settings\nSUFeedURL=https://github.com/%s/releases/latest/download/appcast.xml\n"
                    "SUPublicEDKey=%s\n" % (repository, public_line))
    return path

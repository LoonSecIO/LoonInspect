#!/usr/bin/env python3
"""Reads and checks the Mac app's update feed (appcast.xml) with the public key alone (#1074).

A release carries a feed that says which build it offers and where its archive is. Sparkle in an
installed app trusts the feed only if it is signed by the EdDSA (Ed25519) key the app carries, and
the archive only if the feed's signature for it holds. This file is how the release scripts check
the same two signatures, and that the feed describes the release it is on, without the private
key: a job that makes a draft, and the one that checks a publication, hold no secret.

    update_feed.py check --stage made|draft|published --tag v1.6.0 --repository OWNER/NAME \\
        --key <SUPublicEDKey> --feed-url <SUFeedURL> --feed appcast.xml --archive LoonInspect-1.6.0-arm64.zip \\
        [--previous-tag v1.5.2 --previous-feed its-appcast.xml]
    update_feed.py previous --tag v1.6.0 < tags-of-published-releases-that-carry-a-feed
    update_feed.py add-archive-signature --feed appcast.xml --signature <base64>

`check` prints one sentence and exits 0 when the feed holds, or prints the refusal (what failed,
why, what to do next for that stage) and exits 1. Any other exit is this script failing to reach
an answer. `previous` prints the release before a tag, in version order. `add-archive-signature`
writes the archive's signature into a feed whose item has none (macos/scripts/make-appcast.sh).

The signed part of a feed is delimited as Sparkle 2.10.1 delimits it (Sparkle/SPUExtractSignedFeed.m):
everything before the LAST "<!-- sparkle-signatures:\\n", with the signature on that comment's
"edSignature:" line. An updater parses only that part, and so does this. The Ed25519 check is the
one Sparkle's vendored code makes (Vendor/ed25519-sparkle/src/verify.c), with RFC 8032's bound on
S added. It is plain Python because the publication check runs where no other Ed25519 is at hand;
macos/tests/test_make_appcast.py holds it against CryptoKit and against Sparkle's own tools.
Nothing here signs: the private key is only ever given to Sparkle's tools.
"""

import argparse
import base64
import binascii
import hashlib
import os
import plistlib
import re
import sys
import traceback
import xml.etree.ElementTree as ET

FEED_NAME = "appcast.xml"
CANDIDATE_CHANNEL = "candidate"
SIGNATURES_PREFIX = b"<!-- sparkle-signatures:\n"
SIGNATURES_SUFFIX = b"-->"
SPARKLE = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"
TAG = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z.-]+))?$")
CONF = "macos/update-feed.conf"
INFO_PLIST = "macos/shell/Info.plist"
SECRET = "the secret MACOS_UPDATE_FEED_PRIVATE_KEY of the environment macos-update-feed"

# --- Ed25519, verification only (RFC 8032, section 5.1) -------------------------------------

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)


def _recover_x(y, sign):
    if y >= P:
        return None
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P != 0:
        x = x * SQRT_M1 % P
    if (x * x - x2) % P != 0:
        return None
    if (x & 1) != sign:
        x = P - x
    return x


_BASE_Y = 4 * pow(5, P - 2, P) % P
_BASE_X = _recover_x(_BASE_Y, 0)
BASE = (_BASE_X, _BASE_Y, 1, _BASE_X * _BASE_Y % P)


def point_add(p, q):
    """The sum of two points in extended coordinates (X, Y, Z, T)."""
    a = (p[1] - p[0]) * (q[1] - q[0]) % P
    b = (p[1] + p[0]) * (q[1] + q[0]) % P
    c = 2 * p[3] * q[3] * D % P
    d = 2 * p[2] * q[2] % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def point_mul(scalar, point):
    result = (0, 1, 1, 0)
    while scalar > 0:
        if scalar & 1:
            result = point_add(result, point)
        point = point_add(point, point)
        scalar >>= 1
    return result


def point_decode(encoded):
    y = int.from_bytes(encoded, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % P)


def point_encode(point):
    inverse = pow(point[2], P - 2, P)
    x, y = point[0] * inverse % P, point[1] * inverse % P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def ed25519_verify(public, signature, chunks):
    """Whether `signature` (64 bytes) is `public`'s (32 bytes) over the bytes `chunks` yields."""
    if len(public) != 32 or len(signature) != 64:
        return False
    key = point_decode(public)
    s = int.from_bytes(signature[32:], "little")
    if key is None or s >= L:
        return False
    digest = hashlib.sha512(signature[:32] + public)
    for chunk in chunks:
        digest.update(chunk)
    k = int.from_bytes(digest.digest(), "little") % L
    negated = (P - key[0], key[1], key[2], P - key[3])
    # As Sparkle's verify.c: the point [S]B - [k]A, encoded, is the signature's first half, byte for byte.
    return point_encode(point_add(point_mul(s, BASE), point_mul(k, negated))) == signature[:32]


# --- the feed --------------------------------------------------------------------------------


class Refusal(Exception):
    """The feed does not hold. The message is the whole sentence the operator reads."""


class Unreadable(Exception):
    """A feed that cannot be read as one release's. The message completes "…: <message>"."""


def committed_minimum():
    """(the oldest macOS the app runs on, None), as this checkout's macos/shell/Info.plist says it (LSMinimumSystemVersion,
    #1113), or (None, why it cannot be read). Read here rather than with plutil: the draft and the publication check run
    where there is no plutil. Every job that runs this has the release's own commit checked out."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "shell", "Info.plist")
    try:
        with open(path, "rb") as handle:
            value = plistlib.load(handle).get("LSMinimumSystemVersion")
    except Exception as error:  # a missing or unparsable file: the sentence names it
        return None, "cannot be read (%s)" % error
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(\.[0-9]+){1,2}", value.strip()):
        return None, "has no LSMinimumSystemVersion that is a version such as 26.0 (it holds %r)" % (value,)
    return value.strip(), None


def macos_order(text):
    """A macOS version as integers without trailing zeros, so that 26 and 26.0 are the same; None for no version."""
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", text or ""):
        return None
    parts = [int(part) for part in text.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def decode_base64(text, length):
    """`text` as exactly `length` bytes, or a few words saying what it is instead."""
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError):
        return None, "is not base64"
    if len(raw) != length:
        return None, "decodes to %d bytes" % len(raw)
    return raw, None


def split_feed(data):
    """(the signed part of a feed, its signature as base64 or None), as Sparkle delimits them."""
    start = data.rfind(SIGNATURES_PREFIX)
    if start < 0:
        return data, None
    end = data.find(SIGNATURES_SUFFIX, start + len(SIGNATURES_PREFIX))
    if end < 0:
        return data, None
    try:
        block = data[start + len(SIGNATURES_PREFIX):end].decode("utf-8")
    except UnicodeDecodeError:
        return data, None
    signature = None
    for line in block.splitlines():
        if line.startswith("edSignature:"):
            signature = line[len("edSignature:"):].strip()
    return data[:start], signature


def build_number(text):
    """A build number as integers, so that 10600.72.1 < 10600.100.1 as Sparkle orders them."""
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", text or ""):
        raise Unreadable("its build number (sparkle:version) is '%s', and macos/scripts/build-number.sh makes "
                         "integers joined by dots (10600.72.1)" % (text or ""))
    return tuple(int(part) for part in text.split("."))


def read_item(content):
    """The one item of a feed: what it offers, and where from."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as error:
        raise Unreadable("it is not well-formed XML (%s)" % error)
    items = root.findall("./channel/item")
    if len(items) != 1:
        raise Unreadable("it holds %d items, and a release's feed offers that release alone" % len(items))
    item = items[0]

    def text(name):
        element = item.find(name)
        return (element.text or "").strip() if element is not None else ""

    enclosures = item.findall("enclosure")
    if len(enclosures) != 1:
        raise Unreadable("its item names %d archives (enclosure), and a release has one, its zip" % len(enclosures))
    enclosure = enclosures[0]
    if item.find(SPARKLE + "deltas") is not None:
        raise Unreadable("its item offers delta updates, and a release carries no file for them")
    build = text(SPARKLE + "version") or enclosure.get(SPARKLE + "version", "")
    build_number(build)
    return {
        "build": build,
        "version": text(SPARKLE + "shortVersionString") or enclosure.get(SPARKLE + "shortVersionString", ""),
        "channel": text(SPARKLE + "channel"),
        "link": text("link"),
        "minimum": text(SPARKLE + "minimumSystemVersion"),
        "url": enclosure.get("url", ""),
        "length": enclosure.get("length", ""),
        "signature": enclosure.get(SPARKLE + "edSignature", ""),
    }


def file_chunks(path):
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                return
            yield chunk


def tag_order(tag):
    """A sort key that puts version tags in SemVer order: v1.6.0-rc.1 < v1.6.0-rc.2 < v1.6.0 < v1.6.1."""
    match = TAG.match(tag)
    if not match:
        return None
    core = tuple(int(part) for part in match.group(1, 2, 3))
    if match.group(4) is None:
        return (core, 1, ())
    parts = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in match.group(4).split("."))
    return (core, 0, parts)


# --- what to do next, by stage ---------------------------------------------------------------

RERUN = "run macOS release again from main with the same tag"
NEXT_VERSION = ("Publish the next version from a draft the workflow makes: Actions › macOS release › Run workflow, on "
                "main, with the next tag (after a candidate, the next -rc.N), then publish that draft "
                "(macos/README.md, Release).")


def stage_words(stage, tag):
    if stage == "made":
        return {
            "feed": "The update feed just made for %s" % tag,
            "zip": "the zip it was made from",
            "kept": "No feed was handed on, so this run makes no draft.",
        }
    if stage == "draft":
        return {
            "feed": "The update feed among the built files for %s (%s)" % (tag, FEED_NAME),
            "zip": "the zip beside it",
            "kept": "Nothing was uploaded.",
        }
    return {
        "feed": "The update feed published on %s (%s)" % (tag, FEED_NAME),
        "zip": "the zip published beside it",
        "kept": ("No installed app will take %s from inside the app; its disk image still installs by hand. A published "
                 "release here takes no more files, so this one cannot be mended." % tag),
    }


def check(args):
    tag, stage = args.tag, args.stage
    match = TAG.match(tag)
    if not match:
        raise Refusal("'%s' is not a version tag (vMAJOR.MINOR.PATCH, or a candidate such as v1.2.0-rc.1), so its update "
                      "feed was not checked." % tag)
    version = ".".join(match.group(1, 2, 3))
    candidate = match.group(4) is not None
    words = stage_words(stage, tag)
    feed, kept = words["feed"], words["kept"]
    zip_name = "LoonInspect-%s-arm64.zip" % version
    home = "https://github.com/%s" % args.repository

    def after(made, draft=None, published=NEXT_VERSION):
        """What to do next: one sentence for the feed job, one for the draft job (the same unless given), one after publication."""
        return {"made": made, "draft": draft or made, "published": published}[stage]

    public, why = decode_base64(args.key, 32)
    if public is None or point_decode(public) is None:
        raise Refusal(
            "The update key committed in %s (SUPublicEDKey) is not an Ed25519 public key: it must be the base64 of 32 "
            "bytes, the one line Sparkle's generate_keys -p prints, and what is committed %s. So the feed could not be "
            "checked against it. %s %s"
            % (CONF, why or "is not a point of the curve", kept, after(
                "Correct the line in a pull request (macos/README.md, The update feed's key), then %s." % RERUN,
                published="The commit a tag names does not change, so this check cannot pass for %s: correct the line "
                          "on main in a pull request (macos/README.md, The update feed's key), then publish the next "
                          "version from a draft the workflow makes." % tag)))

    served = "%s/releases/latest/download/%s" % (home, FEED_NAME)
    if args.feed_url != served:
        raise Refusal(
            "The feed address committed in %s (SUFeedURL) is '%s', and a release of %s serves its feed at %s: the file "
            "named %s on the latest release that is not a prerelease. A build sealed with the committed address would "
            "never find this feed. %s Correct the line in a pull request; if the feed is meant to be served from "
            "somewhere else, change where macos/scripts/release-assets.sh puts it in the same pull request."
            % (CONF, args.feed_url, args.repository, served, FEED_NAME, kept))

    with open(args.feed, "rb") as handle:
        data = handle.read()
    content, signature_text = split_feed(data)
    if signature_text is None:
        raise Refusal(
            "%s carries no signature: it does not end with the sparkle-signatures comment that Sparkle's sign_update "
            "appends, and an installed app refuses a feed without one. %s %s"
            % (feed, kept, after(
                "Read the lines above this one for what sign_update said, then %s." % RERUN,
                "The feed job signs the feed and this job only carries it: %s. If it says so again, the feed was "
                "changed between the two jobs." % RERUN)))
    signature, why = decode_base64(signature_text, 64)
    if signature is None or not ed25519_verify(public, signature, [content]):
        raise Refusal(
            "%s is not signed by the update key committed in %s (SUPublicEDKey): its signature %s. An installed app "
            "carries that key, so it would refuse this feed and stay on the version it has. %s"
            % (feed, CONF, why or "does not verify against that key", after(
                "It was signed a moment ago with %s, so that secret is not the private half of the committed key. %s On "
                "the Mac that holds the key, generate_keys -p prints its public half. If that is the committed line, "
                "store the private half in the secret again; if it is not, a pull request corrects the line "
                "(macos/README.md, The update feed's key). Then %s." % (SECRET, kept, RERUN),
                "%s The feed job checks the same signature before it hands the feed on, so the feed was changed between "
                "that job and this one: %s." % (kept, RERUN),
                "%s This happens when a release is created by hand, or its feed replaced, instead of publishing the draft "
                "the workflow made. %s" % (kept, NEXT_VERSION))))

    described = after("The feed is made for the tag given to the run (macos/scripts/make-appcast.sh): check that the run "
                      "was given %s, then %s." % (tag, RERUN))
    try:
        item = read_item(content)
    except Unreadable as error:
        raise Refusal("%s is signed by the committed update key and cannot be read as the feed of one release: %s. %s %s"
                      % (feed, error, kept, described))

    expected_url = "%s/releases/download/%s/%s" % (home, tag, zip_name)
    expected_link = "%s/releases/tag/%s" % (home, tag)
    wrong = None
    if item["version"] != version:
        wrong = "it offers version '%s', and %s is %s" % (item["version"], tag, version)
    elif item["url"] != expected_url:
        wrong = ("the archive it names is '%s', and this release's zip is %s, so an installed app would download "
                 "another release's archive, or nothing" % (item["url"], expected_url))
    elif item["link"] != expected_link:
        wrong = "the release page it links is '%s', and this release's is %s" % (item["link"], expected_link)
    elif candidate and item["channel"] != CANDIDATE_CHANNEL:
        wrong = ("%s is a candidate and its item is %s, not in the channel '%s'. An installed app passes over only the "
                 "items of a channel it was not told to read, so this candidate would be offered to every app that "
                 "reads the feed" % (tag, "in the channel '%s'" % item["channel"] if item["channel"] else "in no channel",
                                     CANDIDATE_CHANNEL))
    elif not candidate and item["channel"]:
        wrong = ("%s is a release and its item is in the channel '%s'. An installed app reads no channel unless it is "
                 "told to, so no app would be offered this release" % (tag, item["channel"]))
    if wrong:
        raise Refusal("%s is signed by the committed update key and does not describe this release: %s. %s %s"
                      % (feed, wrong, kept, described))

    # The oldest macOS the item may be offered to is the one the app opens on (#1113). Sparkle passes over an item whose
    # minimum is above the Mac's macOS and says so; with none, or a lower one, it would install a build that cannot open.
    minimum, unreadable = committed_minimum()
    if unreadable:
        raise Refusal(
            "This commit's %s %s, and the oldest macOS this release's update may be offered to is checked against it, so "
            "the feed was not checked. %s %s"
            % (INFO_PLIST, unreadable, kept, after(
                "Restore LSMinimumSystemVersion, the version the platform in macos/shell/Package.swift names, in a pull "
                "request, then %s." % RERUN,
                published="The commit a tag names does not change, so this check cannot pass for %s: restore the key on "
                          "main in a pull request, then publish the next version from a draft the workflow makes." % tag)))
    stated = macos_order(item["minimum"])
    if stated != macos_order(minimum):
        if not item["minimum"]:
            said = ("it names no oldest macOS for the update (sparkle:minimumSystemVersion), so an installed app on any "
                    "macOS would be offered it, also on one older than %s, where it does not open" % minimum)
        elif stated is not None and stated > macos_order(minimum):
            said = ("it says the update needs macOS %s (sparkle:minimumSystemVersion), and this release opens from macOS "
                    "%s, so an installed app on macOS %s would not be offered it" % (item["minimum"], minimum, minimum))
        else:
            said = ("it offers the update from macOS '%s' (sparkle:minimumSystemVersion), and this release opens only from "
                    "macOS %s, so an installed app on an older macOS would be offered a build that does not open there"
                    % (item["minimum"], minimum))
        raise Refusal(
            "%s is signed by the committed update key and does not describe this release: %s (%s says %s, "
            "LSMinimumSystemVersion). %s %s"
            % (feed, said, INFO_PLIST, minimum, kept, after(
                "generate_appcast writes the item's minimum from the LSMinimumSystemVersion of the app in the zip, so that "
                "app was not built from this commit's %s: check that the zip is the one the notarize job built, then %s."
                % (INFO_PLIST, RERUN),
                "The feed job checks the same before it hands the feed on, so the feed was changed between that job and "
                "this one: %s." % RERUN)))

    size = os.path.getsize(args.archive)
    archive_signature, why = decode_base64(item["signature"], 64)
    if not item["signature"]:
        why = "is missing"
    elif archive_signature is not None and item["length"] != str(size):
        why = "is for a file of %s bytes, and the zip is %d" % (item["length"] or "no stated number of", size)
    elif archive_signature is not None and not ed25519_verify(public, archive_signature, file_chunks(args.archive)):
        why = "does not verify against that file with the committed key"
    if why:
        raise Refusal(
            "%s is signed by the committed update key, and the signature it gives for %s %s (%s). An installed app "
            "checks the archive it downloads against that signature and would throw this one away. %s %s"
            % (feed, zip_name, why, words["zip"], kept, after(
                "The zip is the one this job checked against SHA256SUMS, so the signature was made for something else: "
                "read the lines above this one for what generate_appcast and sign_update said, then %s." % RERUN,
                "The zip or the feed changed between the feed job and this one: %s." % RERUN)))

    offers = "%s (build %s) from %s" % (version, item["build"], item["url"])
    if candidate:
        offers += ", in the channel '%s'" % CANDIDATE_CHANNEL
    report = "%s is signed by the committed update key and offers %s." % (FEED_NAME, offers)
    if stage == "made":
        return report + " Its build number is compared with the previous release's when the draft is made."
    if not args.previous_tag:
        return report + " No earlier release carries a feed, so there was no build number for this one to be higher than."
    try:
        with open(args.previous_feed, "rb") as handle:
            earlier = read_item(split_feed(handle.read())[0])["build"]
    except Unreadable as error:
        return report + (" The feed of %s, the release before it, could not be read for a build number (%s), so the two "
                         "were not compared." % (args.previous_tag, error))
    if build_number(item["build"]) <= build_number(earlier):
        raise Refusal(
            "%s offers build %s, and the feed of %s, the release before it, offers build %s, which is not lower. Sparkle "
            "orders releases by this number and never installs a lower one over a higher, so a Mac on %s would not be "
            "offered %s. A build made by the macOS release workflow gets a higher number than every earlier one "
            "(macos/scripts/build-number.sh); a build made by hand, which has 0 where the run number goes, does not. %s %s"
            % (feed, item["build"], args.previous_tag, earlier, args.previous_tag, tag, kept,
               after("Build %s with the workflow: %s." % (tag, RERUN))))
    return report + " Its build number is higher than %s's, %s." % (args.previous_tag, earlier)


def previous(args):
    """The highest tag on standard input that is below --tag in version order, or nothing."""
    mine = tag_order(args.tag)
    if mine is None:
        raise Refusal("'%s' is not a version tag." % args.tag)
    below = [(tag_order(tag), tag) for tag in sys.stdin.read().split() if tag_order(tag) is not None and tag_order(tag) < mine]
    return max(below)[1] if below else ""


def add_archive_signature(args):
    """Write the archive's signature onto the feed's one enclosure, which generate_appcast left without one."""
    if decode_base64(args.signature, 64)[0] is None:
        raise Refusal("What sign_update printed for the archive is not an Ed25519 signature (the base64 of 64 bytes), so "
                      "it was not written into the feed.")
    with open(args.feed, "rb") as handle:
        data = handle.read()
    tags = re.findall(rb"<enclosure\b[^>]*>", data)
    if len(tags) != 1:
        raise Refusal("The feed generate_appcast wrote names %d archives (enclosure), and a release has one, its zip, so "
                      "the archive's signature was not written into it." % len(tags))
    tag = tags[0]
    attribute = b'sparkle:edSignature="' + args.signature.encode("ascii") + b'"'
    if b"sparkle:edSignature=" in tag:
        if attribute not in tag:
            raise Refusal("generate_appcast and sign_update gave two different signatures for the same archive with the "
                          "same key, so the feed was not signed.")
        return "the archive's signature was already in the feed"
    end = b"/>" if tag.endswith(b"/>") else b">"
    with open(args.feed, "wb") as handle:
        handle.write(data.replace(tag, tag[:-len(end)].rstrip() + b" " + attribute + end))
    return "the archive's signature was written into the feed"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check")
    checking.add_argument("--stage", required=True, choices=["made", "draft", "published"])
    checking.add_argument("--tag", required=True)
    checking.add_argument("--repository", required=True)
    checking.add_argument("--key", required=True)
    checking.add_argument("--feed-url", required=True)
    checking.add_argument("--feed", required=True)
    checking.add_argument("--archive", required=True)
    checking.add_argument("--previous-tag", default="")
    checking.add_argument("--previous-feed", default="")
    checking.set_defaults(run=check)
    before = commands.add_parser("previous")
    before.add_argument("--tag", required=True)
    before.set_defaults(run=previous)
    adding = commands.add_parser("add-archive-signature")
    adding.add_argument("--feed", required=True)
    adding.add_argument("--signature", required=True)
    adding.set_defaults(run=add_archive_signature)
    args = parser.parse_args(argv)
    try:
        print(args.run(args))
        return 0
    except Refusal as refusal:
        print(refusal)
        return 1
    except Exception:  # not an answer about the feed: say so with a status of its own
        traceback.print_exc()
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

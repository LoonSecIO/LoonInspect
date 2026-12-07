# Release notes

Status: **convention**, 2026-11-18 ([#811](https://github.com/LoonSecIO/LoonInspect/issues/811)).
One file per release, `<tag>.md`, written in the pull request that prepares the release.
**macOS release** turns it into the GitHub release's body when it makes the draft
([`macos/README.md`](../../macos/README.md#release)); a candidate's draft gets one line instead.

**The header** is everything above the file's first rule, a line holding only `---`, and the
draft leaves it out. It is a `# LoonInspect <tag>: release notes` title and a `Status:` line
saying that this is the draft for the tag, that everything below the rule becomes the release's
body, and that the lines marked `*(filled in at the tag)*` are filled in then. At publication
`release.yml` appends the upgrade notes beneath the body.

**The marker** is `*(filled in at the tag)*`, written whole on one line. Any `*(filled in …)*`
is read as the marker, so the `*(filled in then)*` of older files is caught as well, and the
notes use that form for nothing else.

- On `Release commit: *(filled in at the tag)*` the draft run writes the commit it built.
- Every other marked line is a person's to fill, on the draft. The draft run's notice and summary
  list them with their count, beside whether `Publish images` has built the commit. A release
  published with one still in its body fails the publication check, which names the lines
  ([`troubleshooting.md`](../troubleshooting.md) §25); a published release's notes can still be
  edited.

**What a draft owes before it is published.** The draft run's notice, repeated in the run's
summary, says each of these, and publication cannot be taken back:

- Its files, whole: the disk image, the zip and `SHA256SUMS`.
- Its update feed, once an update key is committed
  ([`macos/README.md`](../../macos/README.md#the-update-feeds-key)): `appcast.xml`, signed by that
  key, offering this release's version from this release's zip, with a build number higher than
  the release before it. The draft is not made without one, so a draft that exists has it; the
  notice says what the feed offers and which release its build number was compared with. Until a
  key is committed the notice says no feed is owed, and the draft holds three files.
- Its notes, with no line still marked (above).
- Its images: a `Publish images` run that succeeded for the commit.

A release published without the feed it owes fails the publication check, and nothing can add
the file afterwards: installed apps are offered that version only by a later release that
carries a feed ([`troubleshooting.md`](../troubleshooting.md) §25).

[`v1.1.0.md`](v1.1.0.md) came before this convention and is a published release's record, so it
stays as it was published.

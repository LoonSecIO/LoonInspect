"""The vulnerability library: the corpus epoch this container has loaded (#248).

The corpus is **Jamf-derived, compiled elsewhere, and arrives complete** — one signed
link a day, riding the response of the data-sharing exchange this container already
makes (`app.core.sharing`, docs/data-sharing.md). Ruled 2026-09-10. The container
downloads a published epoch when its signature moves, verifies every byte of it against
the manifest it carries, and replaces the previous epoch in one transaction. Nothing here
asks a server about one app, ever: the join is local, keyed on the content keys the fleet
already computes (docs/vulnerabilities.md §4f), and the answer is read from stored rows.

**Three properties, and each is a refusal rather than a hope.**

*Whole or not at all.* The manifest is verified — the signature the pointer named, every
object's digest, every object's byte count and row count, and every row's shape — before
the first row is written. A failure leaves the previous epoch serving, which is stale and
correct rather than fresh and wrong, and says so in one line an operator can read
(docs/troubleshooting.md §5).

*A row is the only thing that means "clean".* `findings()` answers with a row's
aggregates or with `None`, and never with `()` derived from a missing row — the hash-join
trap §4f names. An assessed-and-clean build ships as a row with no ids; a build nobody
assessed has no row and reads `unknown_app`.

*The tier gate is the tenant.* #281's Option A, as §8 reads it since 2026-09-11: a pod
that has not consented never exchanges, so it is never handed a link and loads nothing —
and because the library is one global artifact on a pod whose tiers are per tenant,
`loaded_corpus()` also answers `NO_CORPUS` to a tenant whose own tier is `off`, even
while the pod holds an epoch. `read_tenant_tier` below is what fills that in, once per
unit of work; `earned_corpus` is the one call every consumer makes.

**What is deliberately not here.** The per-build join at judge time and the stored answer
on `app_catalog` and `installed_apps` — #381, built 2026-09-11 in `app.catalog.service` and
`app.core.vuln_answer`, because they need the tenant's own rows. The one thing this module
lends that half is `loaded_epoch_signature()`: which epoch is answering, so a stored answer
can be checked against it without widening the `VulnCorpus` protocol and without a query.
What is not *anywhere* any more is the branch that would have turned a
rowless build into a clean bill because its title was compiled under an unmoved Jamf
stamp: **withdrawn by ruling R-D, 2026-09-11**, on two measurements from the Jamf
enumeration — one `key_title` is shared by sixteen Wireshark titles, so there is no single
stamp to compare against, and the two enumerations of the same catalog differ by ~5,000
versions, so a pod can hold a build the compiler never saw and that build would have read
clean. This module stores the titles object as **coverage metadata** and exposes it
(`compiled_title`) for #381's statistics; it is not a verdict input here and must not
become one there. A build with no row reads `unknown_app`.
"""

from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import logging
import re
import tarfile
import zlib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

import httpx
from sqlalchemy import delete, insert, literal, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.egress import (
    UNPARSEABLE_URL,
    BlockedCorpusUrl,
    blocked_address_reason,
    corpus_url_for_log,
    refuse_blocked_resolution,
    validate_corpus_url,
)
from app.core.tenancy import get_tenant_id
from app.core.user_agent import build_user_agent
from app.core.vuln import (
    SEVERITY_BANDS,
    TIER_OFF,
    AssessedBuild,
    VulnCorpus,
    VulnFinding,
    install_corpus,
    install_tenant_tier,
    loaded_corpus,
)
from app.models.schema import (
    DataSharingSettings,
    VulnCorpusRelease,
    VulnCorpusReleaseRow,
    VulnCorpusReleaseTitle,
    VulnLibraryEpoch,
    VulnLibraryRow,
    VulnLibraryTitle,
)

logger = logging.getLogger(__name__)

# The one format this container knows. A consumer that does not know the value refuses the
# epoch and never guesses (the epoch contract, §3) — which is what makes a future
# `epoch/2` a new format rather than a silent misread of the old one.
EPOCH_FORMAT = "epoch/1"

# The three objects this container reads. An epoch may carry more — the format's
# additive-only clause promises exactly that, and the community `verdicts` object this
# channel is next in line for is precisely a fourth entry. So an unknown member under the
# epoch-id directory, and an unknown entry in the manifest's `objects`, are **passed
# over** rather than refused: a reader that refused them would freeze every deployed
# container at its last three-object epoch the day the fourth shipped, and containers in
# the field cannot be updated in lockstep.
#
# Passing over is not silence. `read_bundle` counts and names what it ignored and the
# import line says so, because a corpus that quietly grew an object nobody reads is a fact
# an operator should be able to see (the epoch contract, §3).
#
# The path rules are still enforced whatever the member is called — one top-level
# directory named by the epoch id, no absolute path, no `..`, regular files only, the size
# ceilings below — because this arrives over a link and `tarfile` writes outside its
# destination happily if asked.
MANIFEST_NAME = "manifest.json"
ROWS_NAME = "rows.jsonl.gz"
TITLES_NAME = "titles.jsonl.gz"
_MEMBERS = (MANIFEST_NAME, ROWS_NAME, TITLES_NAME)

# Ceilings, not budgets. The bundle is gzip over tar and the objects are gzip over JSON
# Lines, so a small download can decompress into an arbitrarily large one; a cap is the
# only thing between a hostile or broken publisher and this container's memory. So each is
# checked before the thing it covers is held. Generous enough that a real epoch — the Jamf
# catalog's assessed builds — is nowhere near them: 32,326 rows download as about 5 MB.
_MAX_BUNDLE_BYTES = 64 * 1024 * 1024
# The bundle unpacked, every member of it. The objects are gzip already, so a real bundle
# unpacks to about what it weighed on the wire.
_MAX_UNPACKED_BYTES = 64 * 1024 * 1024
# The part of it that names the members: 512 bytes each, more for a long name. A cap of its
# own, because `tarfile` keeps every header and copies a shared one onto each member.
_MAX_HEADER_BYTES = 64 * 1024
# One object inflated: room for `_MAX_ROWS` rows at the 1.6 KB one takes today. It is read a
# line at a time and never held whole, so this bounds the work rather than the memory.
_MAX_OBJECT_BYTES = 160 * 1024 * 1024
# One JSON text, the manifest or a line: `json.loads` can build twenty times what it reads.
_MAX_JSON_BYTES = 1024 * 1024
# What an epoch may have this container keep, now and again at every start: the lines of one
# object, and the ids its rows name. About three and five times what a real epoch holds.
_MAX_ROWS = 100_000
_MAX_IDS = 2_000_000
# The other strings it keeps, held to ASCII as well as to their columns: one character past
# that makes Python spend up to four bytes on every character of the string. A key is held to
# the format's own shape. A title is only coverage metadata, so not to how Jamf spells one.
_KEY = re.compile(r"v1:[0-9a-f]{64}")
_TITLE_TEXT = re.compile(r"[ -~]{0,64}")
# The most a count may say. A larger one fails the pages that read a row's counts in SQL
# (`vuln_answer.counted`), and Python keeps an integer of any size: `1e308` takes 164 bytes.
_MAX_COUNT = 2**31 - 1
_INFLATE_STEP = 64 * 1024
_DOWNLOAD_TIMEOUT_SECONDS = 60.0
_MAX_REDIRECTS = 3

# Where a DNS64 resolver puts an IPv4 address for a network that has only IPv6 (RFC 6052).
_NAT64 = ipaddress.ip_network("64:ff9b::/96")

# Rows are written in chunks for the same reason `app.catalog.index` writes its index in
# chunks: one statement per epoch would build a parameter list the driver has to hold
# whole.
_CHUNK = 1000

_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class CorpusRefused(Exception):
    """An epoch this container will not import, and the state it is refused under.

    `state` is one of the words `docs/troubleshooting.md` §5 walks — `download_failed`,
    `bundle_malformed`, `signature_mismatch`, `digest_mismatch`, `object_not_utf8`,
    `epoch_malformed`, and `pointer_unusable` for a link that never became a download — and
    the message is the operator's sentence: what failed, why, and what to check
    (docs/diagnosability.md rule 3). Raised, logged once at the import site, and never
    re-raised at a device sync: a refused epoch changes nothing, so the previous one keeps
    answering.

    `http_status` is the status the link's host answered with, when the refusal is one; the
    patch-policy feed (#614) records it beside the host. The corpus's sentence already names it.
    """

    def __init__(self, state: str, message: str, *, http_status: int | None = None) -> None:
        super().__init__(message)
        self.state = state
        self.http_status = http_status


@dataclass(frozen=True, slots=True)
class CorpusPointer:
    """`response["corpus"]` — where the current epoch is, and whether it moved.

    `signature` is the sha256 of the epoch's own manifest, and **equality is the only
    operation** the format licenses: never ordered, never compared for distance, never
    parsed. A rollback moves the pointer to a lower epoch id and must still be imported,
    which is exactly what a signature comparison gets right and a version comparison gets
    wrong.

    **`asof` is optional, and nothing here reads it.** The format's own words: *"the
    manifest is the authority; the pointer is a copy"* — `read_bundle` dates the epoch
    from `manifest.asof` and this field is a convenience for a server answering a link
    from one object read. It was added to the pointer after the first pointers were
    written, so a pointer without it is an older pointer and not a broken one; refusing
    the epoch over a field this container never consults would be a silent `off` bought
    for nothing.
    """

    signature: str
    asof: datetime | None
    url: str


@dataclass(frozen=True, slots=True)
class TitleCoverage:
    """One line of `titles.jsonl` — **coverage metadata about a Jamf title**, and never a
    verdict input (ruling R-D, 2026-09-11: verdicts come from rows alone).

    `title_id` is Jamf's own title id and is what the object is unique on. `key_title` is
    the container's `app.title` key over `(appName, bundleId)` and **repeats** — sixteen
    Wireshark titles in Jamf's catalog share one — so it is an index and never a key. That
    is the whole reason the id arrived: keying this object on `key_title` would have
    silently collapsed fifteen of those sixteen and left one arbitrary stamp answering for
    all of them.

    `catalog_last_modified` is kept as **the string Jamf wrote**, never parsed into a
    datetime: the comparison #381 makes with it is string *equality* against the pod's own
    catalog, in either direction, and parsing invites a tolerance nobody ruled.
    """

    title_id: str
    key_title: str
    catalog_last_modified: str
    versions_compiled: int


@dataclass(frozen=True, slots=True)
class VulnLibrary:
    """One loaded epoch, in the shape the read path asks it questions in.

    Held in memory because `loaded_corpus()` is synchronous and carries no session — a
    page renders ~100 apps and must not issue ~100 queries ("cache, don't calculate").
    The rows are the epoch's, so the size is the compiler's business rather than the
    fleet's: it does not grow with devices.

    Since #381 this is the **loader's own view of what it imported**, not the read path's
    lookup: the per-build answer is a column on `app_catalog`, joined once per distinct
    build in SQL against `vuln_library_rows`, and a page or an event reads that. What is
    still read from here is `as_of` — the `corpusAsOf` stamp — and `signature`, which is how
    a stored answer says which epoch produced it.
    """

    epoch_id: str
    signature: str
    as_of: date
    asof_at: datetime
    loaded_at: datetime
    rows: Mapping[str, AssessedBuild]
    # Keyed by `title_id`, which is what the object is unique on. `key_title` repeats, so
    # there is deliberately no by-key map here: #381 reads the table, which carries the
    # index on `key_title` that a one-to-many lookup actually needs.
    titles: Mapping[str, TitleCoverage]
    # The object names this container passed over — additive entries a newer container
    # reads. Named on the import line, empty on every epoch published so far.
    ignored: tuple[str, ...] = ()

    def row_for(self, key_full: str) -> AssessedBuild | None:
        """The assessed build, or `None` for *this epoch did not assess this build*."""
        return self.rows.get(key_full)

    def compiled_title(self, title_id: str) -> TitleCoverage | None:
        """**Coverage metadata** for one Jamf title id: what the epoch compiled, and when
        the catalog it compiled against was last modified. `None` means this epoch did not
        compile that title.

        Not a verdict, and not an input to one (R-D). Nothing in the read path calls it;
        it exists so #381 can report how much of a tenant's catalog an epoch covered.
        """
        return self.titles.get(title_id)


class LibraryCorpus:
    """`VulnCorpus` over a loaded epoch — what the gate hands back, and what dates an answer.

    Since #381 the wire and the page do not ask it per app: they ask
    `app.core.vuln_answer.StoredAnswers`, over the answer this epoch's rows were joined into
    at judge time. This stays the loaded epoch itself, so `as_of` is the one `corpusAsOf`
    every surface stamps, `loaded_epoch_signature()` can say which epoch that is, and a
    caller that does hold the library — the importer, a test — still gets a straight answer.

    `findings()` answers with the row's `AssessedBuild` or with `None`, and with nothing
    else. It deliberately does **not** consult `key_title`, and since ruling R-D
    (2026-09-11) nothing ever will: the verdict comes from `rows.jsonl` alone, so a rowless
    build reads `unknown_app` — dated, never zero, and never a clean bill for a build this
    container cannot prove was assessed (§4f). `key_title` stays on the signature because
    the protocol is #249's and the wire's question is still "does the corpus know this app
    at all"; the library's answer to it is simply that a row is the only evidence.
    """

    __slots__ = ("library",)

    def __init__(self, library: VulnLibrary) -> None:
        self.library = library

    @property
    def as_of(self) -> date | None:
        return self.library.as_of

    def findings(self, *, key_title: str, key_full: str) -> AssessedBuild | Sequence[VulnFinding] | None:
        return self.library.row_for(key_full)


# --- the pointer, read off the exchange response ---------------------------------------


def corpus_pointer(value: object) -> CorpusPointer | None:
    """`response["corpus"]`, or `None` for "nothing today".

    Tolerant by contract, like every other field of that response: a wrong type, a missing
    signature, a missing URL and a URL this container will not dial are all "no pointer",
    never an error — a collector that answers `{}` is a valid peer, and the exchange must
    not fail on a field the server has not implemented yet.

    **An absent `corpus` key is silent; a present one that cannot be used is not.** No
    pointer at all is the ordinary case and says nothing. But a server that named a corpus
    and got nowhere is a fact an operator has to be able to find: every drop below logs
    the reason it dropped, at warning, because the alternative is a silent `off` that
    looks exactly like an epoch that never moved (docs/troubleshooting.md §5).

    `asof` is read when it parses and left `None` when it does not — it is a copy of the
    manifest's own field, the manifest is the authority, and nothing here consults it.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        return _no_pointer(f"the exchange's `corpus` field is a {type(value).__name__} and the format states an object")
    signature, url = value.get("signature"), value.get("url")
    if not isinstance(signature, str):
        return _no_pointer("the exchange named a corpus with no signature, so nothing could say whether it moved")
    if len(signature) != 64 or not all(c in "0123456789abcdef" for c in signature):
        return _no_pointer("the exchange named a corpus whose signature is not a sha256 digest")
    if not isinstance(url, str):
        return _no_pointer("the exchange named a corpus with no link to download it from")
    try:
        url = validate_corpus_url(url)
    except BlockedCorpusUrl as exc:
        return _no_pointer(f"the exchange named a corpus link this container refuses ({exc})")
    return CorpusPointer(signature=signature, asof=_parse_timestamp(value.get("asof")), url=url)


def _no_pointer(because: str) -> None:
    """One dropped pointer, with the reason named. Warning rather than debug: the day this
    fires, `assessment` reads `off` for every app and this line is the only thing that
    says why."""
    logger.warning(
        "vulnerability library not updated: %s. Every app reads assessment: off until a usable link arrives "
        "(docs/troubleshooting.md §5)",
        because,
        extra={"state": "pointer_unusable"},
    )
    return None


def _parse_timestamp(value: object) -> datetime | None:
    """The format's one timestamp shape: `YYYY-MM-DDTHH:MM:SSZ`, UTC, no fractional part.
    Anything else is not a timestamp this container will store as `corpusAsOf`."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, _TIMESTAMP_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


# --- the download, and the verification that stands between it and the database --------


async def download_bundle(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> bytes:
    """The transfer bundle, over the exchange's own injectable transport.

    The transport is a parameter for the reason `post_exchange` has one: a test drives the
    whole loader against the committed fixture epoch with no network at all, which is also
    the only way to assert what happens to a truncated or tampered download.

    **The ceiling is enforced while the body streams, not after it lands.** Reading the
    whole response first and measuring it afterwards bounds what is *kept* and not what is
    *read*: a publisher answering with ten gigabytes would be refused only once ten
    gigabytes were in this container's memory, which is the failure the cap exists to
    prevent rather than a cap on it.

    The work is `download_signed`'s, which the patch-policy document's download shares (#614);
    this is the corpus's call of it, with the corpus's words and ceiling, read when it is called.
    """
    return await download_signed(url, what="corpus", max_bytes=_MAX_BUNDLE_BYTES, transport=transport)


async def download_signed(
    url: str,
    *,
    what: str,
    max_bytes: int,
    transport: httpx.AsyncBaseTransport | None = None,
    resolve: bool | None = None,
) -> bytes:
    """One object behind a signed link the exchange named: the corpus bundle, or LoonSec's
    patch-policy document (#614, `app.core.patch_policy_feed`).

    `what` is the object's name in every sentence (`the corpus link…`, `the patch-policy
    download…`) and the User-Agent's comment; `max_bytes` is its ceiling. Everything else is one
    rule for both: a capped stream, redirects followed by hand with every hop validated, and no
    part of a signed URL in any refusal.

    `resolve` asks where each hop's name goes before it is dialled. A `transport` that is handed
    in answers for every name itself, so there it is off unless a test asks for it.
    """
    headers = {"User-Agent": build_user_agent(what), "Accept-Encoding": "identity"}
    link, went = f"the {what} link", "points"
    resolve = transport is None if resolve is None else resolve
    try:
        url = await _dialable(url, link, resolve=resolve)
        async with httpx.AsyncClient(timeout=_DOWNLOAD_TIMEOUT_SECONDS, transport=transport, follow_redirects=False) as client:
            # Redirects are followed by hand, and **every hop is validated like the first**.
            # `follow_redirects=True` would hand the egress rules a one-hop guarantee: the
            # link passes, and a `302` then points the request at 169.254.169.254 with
            # nothing checking. Three hops is more than a signed object store needs.
            for _ in range(_MAX_REDIRECTS + 1):
                async with client.stream("GET", url, headers=headers) as response:
                    if response.is_redirect and response.has_redirect_location:
                        went = "redirected"
                        url = await _dialable(str(response.next_request.url), link, resolve=resolve)
                        continue
                    response.raise_for_status()
                    data = await _read_capped(response, what=what, max_bytes=max_bytes)
                break
            else:
                raise CorpusRefused("download_failed", f"{link} redirected more than {_MAX_REDIRECTS} times")
    except BlockedCorpusUrl as exc:
        raise CorpusRefused("download_failed", f"{link} {went} somewhere this container refuses: {exc}") from exc
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        # `InvalidURL` is neither of the others: httpx raises it while it reads a redirect that leads to no web address
        # (`javascript:`, `mailto:`), before the hop can be judged here.
        # HTTP errors can include the complete presigned URL. Keep only a safe category.
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        reason = f"HTTP {status}" if status is not None else type(exc).__name__
        raise CorpusRefused("download_failed", f"the {what} download did not complete ({reason})", http_status=status) from None
    return data


async def _dialable(url: str, link: str, *, resolve: bool) -> str:
    """One hop's URL, or `BlockedCorpusUrl` when this container should not dial where it goes.

    Judged by the host httpx will dial, which is not always the one `urlsplit` reads: httpx
    takes an ideographic full stop for a dot, and `localhost.` is `localhost`. Then by where
    that name resolves, asked about exactly as it will be dialled, its last dot included. A
    name can still move between this answer and the dial (`refuse_blocked_resolution`).
    """
    url = validate_corpus_url(url, name=link)
    try:
        host = httpx.URL(url).raw_host.decode("ascii")
        dialled, unrooted = (str(httpx.URL(scheme="https", host=name)) for name in (host, host.rstrip(".")))
    except httpx.InvalidURL:
        raise BlockedCorpusUrl(f"{link} is not a URL this server can parse: {UNPARSEABLE_URL}") from None
    validate_corpus_url(unrooted, name=link)
    if resolve:
        await refuse_blocked_resolution(dialled, field=link, refusal=BlockedCorpusUrl, reason_for=_store_address_reason)
    return url


def _store_address_reason(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    """`blocked_address_reason`, asked about the IPv4 address inside a DNS64 answer. The answer
    itself reads as reserved, which would refuse every store that has no IPv6 address."""
    if address in _NAT64:
        address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return blocked_address_reason(address)


async def _read_capped(response: httpx.Response, *, what: str, max_bytes: int) -> bytes:
    """The response body, or a refusal at the first chunk that crosses the ceiling.

    Raised from inside the stream so the connection is dropped where it is: `CorpusRefused`
    is neither an `httpx.HTTPError` nor a `ValueError`, so it passes the caller's handlers
    untouched and arrives as the named state rather than as "the download did not
    complete", which would be the wrong sentence for a publisher that answered perfectly
    well with far too much.

    Counted as sent. `aiter_bytes` inflates a Content-Encoding first, so the ceiling would see
    a small body only once it was a large one. Asked for `identity`, an answer has none.
    """
    chunks: list[bytes] = []
    size = 0
    # A transport that answers from memory, as the test suite's does, has nothing left to stream.
    body = response.aiter_bytes() if response.is_stream_consumed else response.aiter_raw()
    async for chunk in body:
        size += len(chunk)
        if size > max_bytes:
            raise CorpusRefused(
                "download_failed",
                f"the {what} download passed the {max_bytes}-byte ceiling this container accepts and was stopped "
                "there; nothing was imported",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@dataclass(frozen=True, slots=True)
class Epoch:
    """A verified epoch, in memory, before anything is written."""

    epoch_id: str
    signature: str
    asof: datetime
    manifest: Mapping[str, object]
    rows: Mapping[str, AssessedBuild]
    titles: Mapping[str, TitleCoverage]
    # Objects this epoch carries and this container does not read — the additive-only
    # clause in effect. Counted and named rather than silently dropped.
    ignored: tuple[str, ...] = ()


def read_bundle(data: bytes, *, signature: str) -> Epoch:
    """Verify a downloaded bundle whole, and answer with what it contains.

    In order, because each step is what makes the next one meaningful: the member paths
    are ones the format licenses; the manifest inside the bundle is the one the pointer
    signed; the manifest is a format this container knows; **the objects this container
    reads** are present, are the length they claim and hash to the digest they claim;
    every line is a row this container can store; and each holds the number of lines it
    claims. Only then does the caller touch the database.

    An object neither in that list is passed over and named, not refused (see `_MEMBERS`).
    """
    top, members = _bundle_members(data)
    manifest_bytes = members[MANIFEST_NAME]
    actual = hashlib.sha256(manifest_bytes).hexdigest()
    if actual != signature:
        raise CorpusRefused(
            "signature_mismatch",
            f"the downloaded corpus is not the one the exchange pointed at: its manifest hashes to {actual[:12]}… and the "
            f"exchange named {signature[:12]}…",
        )

    manifest = _manifest(manifest_bytes)
    epoch_id = str(manifest["epoch_id"])
    if top != epoch_id:
        # The directory the members live under is named by the epoch id. A bundle whose
        # two halves disagree about which epoch it is has one of them wrong, and there is
        # no way to tell which.
        raise CorpusRefused(
            "bundle_malformed", f"the corpus bundle unpacks under {top!r} and its manifest calls the epoch {epoch_id!r}"
        )
    objects = manifest.get("objects")
    if not isinstance(objects, Mapping):
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s manifest does not list its objects")

    stated: dict[str, object] = {}
    for name in (ROWS_NAME, TITLES_NAME):
        described = objects.get(name)
        if not isinstance(described, Mapping):
            raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s manifest does not describe {name}")
        _verify_stored(epoch_id, name, members[name], described)
        stated[name] = described.get("rows")

    # Everything else the epoch carries, whether the manifest listed it, the bundle held
    # it, or both. Sorted so the log line reads the same on every container.
    ignored = tuple(sorted((set(objects) | set(members)) - set(_MEMBERS)))

    rows: dict[str, AssessedBuild] = {}
    named = 0
    for index, line in _json_lines(epoch_id, ROWS_NAME, members[ROWS_NAME], stated[ROWS_NAME]):
        key_full, row = _row(epoch_id, index, line)
        rows[key_full] = row
        named += len(row.ids)
        if named > _MAX_IDS:
            raise CorpusRefused(
                "epoch_malformed",
                f"epoch {epoch_id}'s rows name more than {_MAX_IDS} vulnerability ids, the most this container accepts",
            )
    titles: dict[str, TitleCoverage] = {}
    for index, line in _json_lines(epoch_id, TITLES_NAME, members[TITLES_NAME], stated[TITLES_NAME]):
        coverage = _title(epoch_id, index, line)
        titles[coverage.title_id] = coverage

    asof = _parse_timestamp(manifest.get("asof"))
    if asof is None:
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s manifest carries no usable `asof`, so nothing could date it")
    return Epoch(epoch_id=epoch_id, signature=signature, asof=asof, manifest=manifest, rows=rows, titles=titles, ignored=ignored)


def _bundle_members(data: bytes) -> tuple[str, dict[str, bytes]]:
    """The top-level directory and every member by bare name, or a refusal naming what the
    bundle carried instead.

    Read into memory rather than extracted: a `tarfile` asked to write a member called
    `../etc/x` will do it, and the surest way not to be traversed is never to write. The
    contract's own path rules are enforced anyway — one top-level directory named by the
    epoch id, no absolute path, no `..`, regular files only — because a bundle that breaks
    them is not one this container should be reading at all.

    **What is not enforced is the member list.** A member this container does not know is
    carried back like any other and passed over by `read_bundle`; only the three it reads
    are required. The rule the refusals here defend is *where* a member may live, which is
    a safety property of unpacking something that arrived over a link; *what* an epoch may
    contain is the format's additive-only clause and grows without this container.
    """
    members: dict[str, bytes] = {}
    top: str | None = None
    try:
        unpacked = b"".join(_inflated(data, _MAX_UNPACKED_BYTES))
        with tarfile.open(fileobj=_TarHeaders(unpacked), mode="r:") as bundle:
            for member in bundle:
                name = member.name
                shown = name if len(name) <= 200 else f"{name[:200]}…"
                if not member.isreg():
                    raise CorpusRefused("bundle_malformed", f"the corpus bundle carries {shown!r}, which is not a regular file")
                if member.issparse():  # regular to `tarfile`, with a size its bytes need not back
                    raise CorpusRefused(
                        "bundle_malformed", f"the corpus bundle carries {shown!r} as a sparse file, which the format does not use"
                    )
                if name.startswith("/") or ".." in name.split("/"):
                    raise CorpusRefused("bundle_malformed", f"the corpus bundle carries {shown!r}, a path outside the epoch")
                parts = name.split("/")
                if len(parts) != 2 or not parts[1]:
                    raise CorpusRefused(
                        "bundle_malformed",
                        f"the corpus bundle carries {shown!r}, and the format puts every member directly under one directory "
                        "named by the epoch id",
                    )
                if top is not None and parts[0] != top:
                    raise CorpusRefused("bundle_malformed", "the corpus bundle carries more than one top-level directory")
                top = parts[0]
                if parts[1] == MANIFEST_NAME and member.size > _MAX_JSON_BYTES:
                    raise CorpusRefused(
                        "bundle_malformed",
                        f"the corpus bundle's {shown!r} is {member.size} bytes, past the {_MAX_JSON_BYTES}-byte ceiling this "
                        "container accepts",
                    )
                payload = unpacked[member.offset_data : member.offset_data + member.size]
                if len(payload) != member.size:
                    raise CorpusRefused("bundle_malformed", f"the corpus bundle ends inside {shown!r}")
                members[parts[1]] = payload
    except (tarfile.TarError, ValueError, OverflowError) as exc:
        raise CorpusRefused("bundle_malformed", f"the corpus download is not a readable bundle: {exc}") from exc
    missing = [name for name in _MEMBERS if name not in members]
    if missing:
        raise CorpusRefused("bundle_malformed", f"the corpus bundle is missing {', '.join(missing)}")
    return str(top), members


class _TarHeaders(io.BytesIO):
    """The unpacked bundle as `tarfile` reads it: its headers, and no more than
    `_MAX_HEADER_BYTES` of them. The members' own bytes are sliced by the caller instead."""

    _taken = 0

    def read(self, size: int = -1) -> bytes:
        self._taken += size
        if self._taken > _MAX_HEADER_BYTES:
            raise CorpusRefused(
                "bundle_malformed",
                f"the corpus bundle takes more than {_MAX_HEADER_BYTES} bytes to name its members, the most this container reads",
            )
        return super().read(size)


def _inflated(raw: bytes, ceiling: int) -> Iterator[bytes]:
    """One gzip stream, a piece at a time, refused at the ceiling rather than measured after it.

    A `ValueError` finishes the caller's sentence. A second stream is refused, not read:
    `gzip.decompress` joins any number of them, at a cost that grows with the square of how
    many there are, and the publisher writes one.
    """
    inflater, source, size = zlib.decompressobj(zlib.MAX_WBITS | 16), io.BytesIO(raw), 0
    while not inflater.eof:
        fed = inflater.unconsumed_tail or source.read(_INFLATE_STEP)
        try:
            piece = inflater.decompress(fed, _INFLATE_STEP)
        except zlib.error as exc:
            raise ValueError(f"it is not gzip this container can read ({exc})") from None
        if not fed and not piece:
            raise ValueError("its gzip stream is cut short")
        size += len(piece)
        if size > ceiling:
            raise ValueError(f"it decompresses past the {ceiling}-byte ceiling this container accepts")
        yield piece
    if inflater.unused_data.strip(b"\0") or source.read().strip(b"\0"):
        raise ValueError("it carries more than one gzip stream")


def _manifest(raw: bytes) -> Mapping[str, object]:
    try:
        manifest = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise CorpusRefused("epoch_malformed", f"the corpus manifest is not JSON: {exc}") from exc
    if not isinstance(manifest, Mapping):
        raise CorpusRefused("epoch_malformed", "the corpus manifest is not an object")
    declared = manifest.get("format")
    if declared != EPOCH_FORMAT:
        raise CorpusRefused(
            "epoch_malformed",
            f"the corpus is published as format {declared!r} and this container reads {EPOCH_FORMAT!r}; update the container",
        )
    epoch_id = manifest.get("epoch_id")
    if not isinstance(epoch_id, str) or not epoch_id.isdigit() or len(epoch_id) < 4:
        raise CorpusRefused("epoch_malformed", f"the corpus manifest's epoch id {epoch_id!r} is not the format's zero-padded id")
    return manifest


def _verify_stored(epoch_id: str, name: str, raw: bytes, described: Mapping[str, object]) -> None:
    """One object's stored bytes checked against the manifest, before anything inflates them.

    The digest is over the object **exactly as stored** — the compressed bytes — which the
    format says out loud because it is the one place two implementations pick differently,
    and a digest over the wrong bytes fails at the consumer after the publisher has
    already promised the epoch is whole.
    """
    if described.get("bytes") != len(raw):
        raise CorpusRefused(
            "digest_mismatch",
            f"epoch {epoch_id}'s {name} is {len(raw)} bytes and its manifest states {described.get('bytes')}; nothing was "
            "imported and the library still answers from the epoch it had",
        )
    actual = hashlib.sha256(raw).hexdigest()
    if actual != described.get("sha256"):
        raise CorpusRefused(
            "digest_mismatch",
            f"epoch {epoch_id}'s {name} does not match the digest its manifest states; nothing was imported and the library "
            "still answers from the epoch it had",
        )


def _json_lines(epoch_id: str, name: str, raw: bytes, stated: object) -> Iterator[tuple[int, Mapping[str, object]]]:
    """One object's rows and the line each is on, read a line at a time: the caller checks one
    before the next is parsed, so the first line this container refuses is the last it holds."""
    rows = 0
    try:
        for index, line in enumerate(_lines(raw), start=1):
            if index > _MAX_ROWS:
                raise CorpusRefused(
                    "epoch_malformed",
                    f"epoch {epoch_id}'s {name} holds more than {_MAX_ROWS} lines, the most this container accepts",
                )
            if len(line) > _MAX_JSON_BYTES:
                raise CorpusRefused(
                    "epoch_malformed",
                    f"epoch {epoch_id}'s {name} line {index} runs past the {_MAX_JSON_BYTES}-byte ceiling this container accepts",
                )
            if not line.strip():
                continue
            rows += 1
            yield index, _json_line(epoch_id, name, index, line)
    except ValueError as exc:
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s {name} could not be decompressed: {exc}") from exc
    if stated != rows:
        raise CorpusRefused("digest_mismatch", f"epoch {epoch_id}'s {name} holds {rows} rows and its manifest states {stated}")


def _lines(raw: bytes) -> Iterator[bytes]:
    """The object's lines, holding one of them and one inflated piece. A line past
    `_MAX_JSON_BYTES` is handed over unfinished, and is the last: the caller refuses it."""
    held = b""
    for piece in _inflated(raw, _MAX_OBJECT_BYTES):
        *whole, held = (held + piece).split(b"\n")
        yield from whole
        if len(held) > _MAX_JSON_BYTES:
            break
    if held:
        yield held


def _json_line(epoch_id: str, name: str, index: int, line: bytes) -> Mapping[str, object]:
    try:
        # Inside the guard, not outside it. An object can pass its digest and still not be
        # text — a publisher that wrote a binary object under a `.jsonl.gz` name digests
        # perfectly well — and an unguarded `.decode` makes that a `UnicodeDecodeError`
        # travelling out of the import, past `load_epoch_if_new`'s `except CorpusRefused`,
        # into the exchange tick's blanket handler, where the operator gets a traceback
        # under "sharing exchange tick failed" instead of the named state §5 promises.
        parsed = json.loads(line.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise CorpusRefused(
            "object_not_utf8",
            f"epoch {epoch_id}'s {name} matches the digest its manifest states but is not UTF-8 text ({exc}); the format "
            "states gzip over UTF-8 JSON Lines, so nothing was imported and the library still answers from the epoch it had",
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s {name} line {index} is not JSON: {exc}") from exc
    if not isinstance(parsed, Mapping):
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s {name} line {index} is not an object")
    return parsed


def _row(epoch_id: str, index: int, line: Mapping[str, object]) -> tuple[str, AssessedBuild]:
    """One `rows.jsonl` line as an `AssessedBuild`, or a refusal naming the line.

    Every invariant the wire model would refuse at enqueue is checked by `AssessedBuild`
    itself, so a malformed epoch fails **here**, once, at import — rather than in the
    middle of a device sync, on whichever fleet happened to install the app the bad row
    describes (docs/vulnerabilities.md §5).
    """
    key_full = line.get("key_full")
    if not isinstance(key_full, str) or not _KEY.fullmatch(key_full):
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s rows line {index} carries no v1 content key")
    counts = line.get("counts")
    oldest = line.get("oldest_published")
    ids = line.get("ids")
    if not isinstance(counts, Mapping) or not isinstance(oldest, Mapping) or not isinstance(ids, list):
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s rows line {index} is not the shape the format states")
    try:
        row = AssessedBuild(
            total=int(counts["total"]),
            kev=int(counts["kev"]),
            severity={band: int(counts[band]) for band in SEVERITY_BANDS},
            oldest_published=_published(oldest.get("total")),
            oldest_published_severity={band: _published(oldest.get(band)) for band in SEVERITY_BANDS},
            ids=tuple(str(value) for value in ids),
            truncated=bool(line.get("truncated")),
        )
        if max(row.total, row.kev, *row.severity.values()) > _MAX_COUNT:
            raise ValueError(f"it carries a count past {_MAX_COUNT}, the most this container accepts")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s rows line {index} was refused: {exc}") from exc
    return key_full, row


def _published(value: object) -> date | None:
    if value is None:
        return None
    parsed = _parse_timestamp(value)
    if parsed is None:
        raise ValueError(f"{value!r} is not an absolute UTC publication timestamp")
    return parsed.date()


def _title(epoch_id: str, index: int, line: Mapping[str, object]) -> TitleCoverage:
    """One `titles.jsonl` line as coverage metadata, or a refusal naming the line.

    `title_id` is required, because it is what the object is unique on and what the table
    is keyed by (R-D). A line without one cannot be stored — and, worse, could not be told
    apart from the fifteen other titles that share its `key_title`.
    """
    title_id = line.get("title_id")
    key_title = line.get("key_title")
    stamp = line.get("catalog_last_modified")
    compiled = line.get("versions_compiled")
    if not isinstance(title_id, str) or not title_id:
        raise CorpusRefused(
            "epoch_malformed",
            f"epoch {epoch_id}'s titles line {index} carries no `title_id`, which is what the object is unique on",
        )
    if not isinstance(key_title, str) or not _KEY.fullmatch(key_title):
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s titles line {index} carries no v1 content key")
    if not isinstance(stamp, str) or not isinstance(compiled, int) or not 0 <= compiled <= _MAX_COUNT:
        raise CorpusRefused("epoch_malformed", f"epoch {epoch_id}'s titles line {index} is not the shape the format states")
    if not _TITLE_TEXT.fullmatch(title_id) or not _TITLE_TEXT.fullmatch(stamp):
        raise CorpusRefused(
            "epoch_malformed",
            f"epoch {epoch_id}'s titles line {index} carries a value that is not 64 or fewer plain ASCII characters",
        )
    return TitleCoverage(title_id=title_id, key_title=key_title, catalog_last_modified=stamp, versions_compiled=compiled)


# --- storage: one epoch at a time, replaced whole --------------------------------------


async def stored_signature(db: AsyncSession) -> str | None:
    """The signature of the epoch this container holds, or `None` for none."""
    return (await db.execute(select(VulnLibraryEpoch.signature))).scalar_one_or_none()


async def retain_current_release(db: AsyncSession, *, manifest: Mapping[str, object] | None = None) -> None:
    """Copy the active projection once, inside the importer's transaction (#621).

    The digest insert serializes duplicate retention; no upsert rewrites old evidence.
    Caller serializes active-library replacement and owns commit/rollback. All rows are
    copied in SQL, avoiding a second Python copy of the whole corpus. The archive is
    reference data, never proof that any tenant acquired this release.
    """
    fields = ("signature", "epoch_id", "asof", "loaded_at", "row_count", "title_count")
    statement = (
        pg_insert(VulnCorpusRelease)
        .from_select(
            (*fields, "manifest"),
            select(*(getattr(VulnLibraryEpoch, name) for name in fields), literal(manifest, type_=JSONB)),
        )
        .on_conflict_do_nothing(index_elements=["signature"])
        .returning(VulnCorpusRelease.signature)
    )
    signature = (await db.execute(statement)).scalar_one_or_none()
    if signature is None:
        return
    for source, target in ((VulnLibraryRow, VulnCorpusReleaseRow), (VulnLibraryTitle, VulnCorpusReleaseTitle)):
        fields = tuple(column.name for column in source.__table__.columns)
        await db.execute(
            insert(target).from_select(
                ("signature", *fields),
                select(VulnLibraryEpoch.signature, *(getattr(source, name) for name in fields))
                .select_from(source)
                .join(VulnLibraryEpoch, VulnLibraryEpoch.signature == signature),
            )
        )


async def store_epoch(db: AsyncSession, epoch: Epoch) -> VulnLibrary:
    """Replace the library with this epoch, in one transaction, and answer with it.

    Delete-then-insert-then-stamp inside a single commit is the whole of "replacing the
    previous epoch atomically": a reader either sees the old epoch entire or the new one
    entire, and the epoch row — the thing `stored_signature` reads and the thing the page
    dates itself from — is written last, so a crash between the rows and the stamp leaves
    a container that re-imports rather than one that claims an epoch it does not hold.
    """
    # Serialize replacements even with retention disabled: an enabled peer must not
    # snapshot a library another process is replacing. Transaction-scoped, never a lease.
    await db.execute(text("SELECT pg_advisory_xact_lock(621, 1)"))
    if settings.vuln_release_retention or settings.vuln_tenant_selection:
        await retain_current_release(db)
    loaded_at = datetime.now(UTC)
    await db.execute(delete(VulnLibraryRow))
    await db.execute(delete(VulnLibraryTitle))
    rows = [
        {
            "key_full": key_full,
            "ids": list(row.ids),
            "truncated": row.truncated,
            "counts": {"total": row.total, "kev": row.kev, **{band: row.severity[band] for band in SEVERITY_BANDS}},
            "oldest_published": {
                "total": _stamp(row.oldest_published),
                **{band: _stamp(row.oldest_published_severity[band]) for band in SEVERITY_BANDS},
            },
        }
        for key_full, row in epoch.rows.items()
    ]
    for start in range(0, len(rows), _CHUNK):
        await db.execute(insert(VulnLibraryRow), rows[start : start + _CHUNK])
    titles = [
        {
            "title_id": coverage.title_id,
            "key_title": coverage.key_title,
            "catalog_last_modified": coverage.catalog_last_modified,
            "versions_compiled": coverage.versions_compiled,
        }
        for coverage in epoch.titles.values()
    ]
    for start in range(0, len(titles), _CHUNK):
        await db.execute(insert(VulnLibraryTitle), titles[start : start + _CHUNK])

    await db.execute(delete(VulnLibraryEpoch))
    db.add(
        VulnLibraryEpoch(
            id=1,
            epoch_id=epoch.epoch_id,
            signature=epoch.signature,
            asof=epoch.asof,
            loaded_at=loaded_at,
            row_count=len(epoch.rows),
            title_count=len(epoch.titles),
        )
    )
    if settings.vuln_release_retention or settings.vuln_tenant_selection:
        await db.flush()
        await retain_current_release(db, manifest=epoch.manifest)
    await db.commit()
    return VulnLibrary(
        epoch_id=epoch.epoch_id,
        signature=epoch.signature,
        as_of=epoch.asof.date(),
        asof_at=epoch.asof,
        loaded_at=loaded_at,
        rows=dict(epoch.rows),
        titles=dict(epoch.titles),
        ignored=epoch.ignored,
    )


def _stamp(value: date | None) -> str | None:
    """A stored publication date, back in the format's own spelling. Dates are what the
    row carries — the day arithmetic belongs to the event's clock (§4d) — so the stored
    JSON keeps midnight UTC rather than inventing a time the epoch never stated."""
    return None if value is None else f"{value.isoformat()}T00:00:00Z"


async def refresh_from_db(db: AsyncSession) -> VulnLibrary | None:
    """Read the stored epoch into this process and put it behind `loaded_corpus()`.

    Called once at startup (`app.main`), and by the importer after it has replaced the
    epoch. That is the whole refresh rule: the answer changes when the epoch row changes
    and at no other time.
    """
    epoch_row = (await db.execute(select(VulnLibraryEpoch))).scalar_one_or_none()
    if epoch_row is None:
        install_corpus(None)
        return None
    try:
        library = await _library_from_rows(db, epoch_row)
    except (KeyError, TypeError, ValueError) as exc:
        install_corpus(None)
        logger.warning(
            "the stored vulnerability library could not be read (epoch %s): %s. Every app reads assessment: off until the "
            "next exchange imports an epoch (docs/troubleshooting.md §5)",
            epoch_row.epoch_id,
            exc,
            extra={"state": "epoch_malformed"},
        )
        return None
    install_corpus(LibraryCorpus(library))
    return library


async def _library_from_rows(db: AsyncSession, epoch_row: VulnLibraryEpoch) -> VulnLibrary:
    """The stored epoch, read back into the shape the read path asks questions in.

    Every row was validated when it was imported, so a refusal here means the store itself
    moved underneath us — which is why the caller names it rather than letting a
    `ValueError` out of startup. Read a batch at a time, because every start pays for what
    this holds: a library that was stored has to be one the container can start with.
    """
    rows = {
        row.key_full: AssessedBuild(
            total=int(row.counts["total"]),
            kev=int(row.counts["kev"]),
            severity={band: int(row.counts[band]) for band in SEVERITY_BANDS},
            oldest_published=_published(row.oldest_published.get("total")),
            oldest_published_severity={band: _published(row.oldest_published.get(band)) for band in SEVERITY_BANDS},
            ids=tuple(row.ids or ()),
            truncated=bool(row.truncated),
        )
        async for row in await db.stream_scalars(select(VulnLibraryRow).execution_options(yield_per=_CHUNK))
    }
    titles = {
        row.title_id: TitleCoverage(
            title_id=row.title_id,
            key_title=row.key_title,
            catalog_last_modified=row.catalog_last_modified,
            versions_compiled=row.versions_compiled,
        )
        async for row in await db.stream_scalars(select(VulnLibraryTitle).execution_options(yield_per=_CHUNK))
    }
    return VulnLibrary(
        epoch_id=epoch_row.epoch_id,
        signature=epoch_row.signature,
        as_of=epoch_row.asof.date(),
        asof_at=epoch_row.asof,
        loaded_at=epoch_row.loaded_at,
        rows=rows,
        titles=titles,
    )


# --- the seam the exchange calls -------------------------------------------------------


async def load_epoch_if_new(
    db: AsyncSession,
    pointer: CorpusPointer,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> VulnLibrary | None:
    """The exchange's corpus channel, end to end. Answers `None` when nothing changed.

    Signature equality decides, and nothing else: an unmoved pointer downloads nothing,
    which is what makes a daily conversation affordable for both sides. A refused epoch is
    logged as the named state it was refused under and swallowed — the previous epoch
    keeps answering, and the container tries again at tomorrow's exchange. It never raises
    into the exchange, because a corrupt corpus must not turn the once-a-day exchange into
    a crash loop.
    """
    current = await stored_signature(db)
    try:
        if current == pointer.signature:
            if settings.vuln_tenant_selection:
                # The flag may have been enabled after a legacy import. Freeze and
                # retain that already-verified projection before granting its delivery.
                await db.execute(text("SELECT pg_advisory_xact_lock(621, 1)"))
                current = await stored_signature(db)
                if current == pointer.signature:
                    await retain_current_release(db)
                await db.commit()
            if current == pointer.signature:
                logger.debug("vulnerability library unchanged (signature %s…)", pointer.signature[:12])
                return None
        # The download is given no name here: it would be held while the rows are stored, which is
        # when an import holds the most.
        epoch = read_bundle(await download_bundle(pointer.url, transport=transport), signature=pointer.signature)
        library = await store_epoch(db, epoch)
    except CorpusRefused as exc:
        logger.warning(
            "vulnerability library not updated: %s. The library still answers from %s; the container tries again at "
            "tomorrow's exchange (docs/troubleshooting.md §5)",
            exc,
            f"the epoch it had ({current[:12]}…)" if current else "nothing, so every app reads assessment: off",
            extra={"state": exc.state, "corpus_url": corpus_url_for_log(pointer.url)},
        )
        return None
    except SQLAlchemyError:
        await db.rollback()
        logger.warning(
            "vulnerability library could not be stored; this process keeps its previously loaded answer. "
            "Check database availability and free storage, then retry Send now "
            "(docs/troubleshooting.md §5)",
            extra={"state": "epoch_store_failed"},
        )
        return None
    install_corpus(LibraryCorpus(library))
    logger.info(
        "vulnerability library updated: epoch %s, generated %s, %d assessed builds and %d titles%s",
        library.epoch_id,
        library.as_of.isoformat(),
        len(library.rows),
        len(library.titles),
        _ignored_clause(library.ignored),
        extra={
            "epoch_id": library.epoch_id,
            "corpus_as_of": library.as_of.isoformat(),
            # Counted and named, in the structured fields as well as the sentence: an
            # epoch that grew an object nobody reads is a fact an operator should be able
            # to search for, and `ignored_objects: 0` is how they know nothing was hidden.
            "ignored_objects": len(library.ignored),
            "ignored_object_names": list(library.ignored),
        },
    )
    return library


def _ignored_clause(ignored: Sequence[str]) -> str:
    """The sentence's tail when an epoch carried objects this container does not read.

    Empty when it did not, so the ordinary line reads exactly as it did before there was
    anything to say — and names the next check when there is, because "why is my new
    object doing nothing" is answered by the container's version and not by this epoch.
    """
    if not ignored:
        return ""
    return (
        f"; {len(ignored)} object(s) this container does not read were passed over ({', '.join(ignored)}) — "
        "the format grows additively, so a newer container reads them"
    )


# --- who may read it: the per-tenant tier gate (#281 Option A, §8) ----------------------


async def read_tenant_tier(db: AsyncSession) -> str:
    """Refresh the acting unit of work's consent and (when enabled) selected-release context.

    The tenant-selection path reads the committed selected release independently of this
    tier; the remaining description is the default legacy serving contract.

    **Once per unit of work, and never per device or per app.** One sweep run, one
    re-emit, one API response, one exchange: the tier is a per-tenant row, the answer is
    the same for every device in that run, and `loaded_corpus()` then reads it from a
    dictionary however many times it is asked ("cache, don't calculate"). `earned_corpus`
    below is the pairing every consumer actually calls.

    Answers `off` outside a tenant context and for a tenant with no settings row — an
    install nobody has answered for has not consented (`get_or_create_settings`' own
    argument, one layer out), and this deliberately does **not** create the row: a read
    path must not manufacture a consent record as a side effect of rendering a page.

    **One source of truth for "which tenant".** The `where` is not redundant with
    row-level security. Without it the row comes from the session's Postgres GUC
    (`session.info["tenant_id"]`) while the cache key comes from the tenancy contextvar,
    and a consent gate with two answers to "which tenant" is one mismatch away from
    installing one tenant's tier under another's key — the single direction this gate is
    not fail-closed in. The two move together on every path today (`app.main.tenant_job`,
    `app.core.database.get_db`, `app.core.auth.authenticate`) and nothing asserted it.
    `DataSharingSettings.tenant_id` is the primary key, so this also makes
    `scalar_one_or_none()` provably single-row rather than single-row by RLS.
    """
    tenant_id = get_tenant_id()
    if tenant_id is None:
        return TIER_OFF
    tier = (
        await db.execute(select(DataSharingSettings.tier).where(DataSharingSettings.tenant_id == tenant_id))
    ).scalar_one_or_none() or TIER_OFF
    install_tenant_tier(tenant_id, tier)
    if settings.vuln_tenant_selection:
        from app.core.vuln_selection import load_selected_corpus

        await load_selected_corpus(db)
    return tier


def loaded_epoch_signature() -> str | None:
    """Which epoch is answering for the acting tenant right now, or `None` for none.

    The one fact #381 needs that the `VulnCorpus` protocol deliberately does not carry.
    The protocol's member set does not widen for it (§4f's own clause: every corpus written
    against `as_of` + `findings` stays a `VulnCorpus`), so this reads the signature off the
    loaded library through the same gate `loaded_corpus()` applies — no epoch, or a tenant
    whose tier is `off`, is `None`, and a stored answer therefore stops being trusted at
    exactly the moment the corpus stops answering.

    **No query, on purpose.** It is called at judge time, once per catalog pass and once
    per device that has an unjudged build, and at read time once per response; a database
    read here would put a statement on the sweep's per-device path for a fact that changes
    once a day.

    Equality is the only operation, as it is everywhere else the signature appears: an
    answer judged against a signature that is no longer this one is stale, whether the
    epoch moved forward or was rolled back.
    """
    corpus = loaded_corpus()
    return corpus.library.signature if isinstance(corpus, LibraryCorpus) else None


async def earned_corpus(db: AsyncSession) -> VulnCorpus:
    """The corpus this tenant has earned — read the tier once, then answer from memory.

    The one call a consumer makes. `loaded_corpus()` on its own is fail-closed by design
    (`app.core.vuln`), so a path that reaches it without having read the tier answers
    `off` rather than answering for a tenant that never consented; this is what turns that
    conservative default into the real answer, at the top of the unit of work.
    """
    await read_tenant_tier(db)
    return loaded_corpus()

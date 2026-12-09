---
question: Can any supported LoonInspect install offer Apple Private Cloud Compute as an explicitly selected cloud destination for Explain, under Apple's eligibility and acceptable-use terms?
owner: kylepazandak
opened: 2026-12-02
review-date: 2026-12-09
---

# Apple Private Cloud Compute as a destination for Explain

Research for [#1028](https://github.com/LoonSecIO/LoonInspect/issues/1028), a follow-up to #960 and
#990. It is a written finding on a `docs/` branch ([BRANCHING.md](../BRANCHING.md) §3.1): no code,
no prototype and no provider change. The finding is the dated entry below.

## 2026-12-02: the finding

**No install method has a path Apple documents as supported. Recommendation: defer.** Outcome
under §3.1: *documentation*. Nothing is filed and nothing is built.

Apple offers Private Cloud Compute (PCC) to third-party developers through one door: an app that
holds a managed entitlement, from a developer in the App Store Small Business Program, distributed
on the App Store. LoonInspect has no such app. The only way a LoonInspect backend can reach PCC
today is Apple's own `fm serve` on a Mac, which is a person's command-line tool under a licence
that restricts programmatic use, started from Terminal in a signed-in session, spending that one
person's daily allowance. A PCC inference was not run and has never been verified.

### How to read this

Every statement carries one of these marks. A section that says it is all one kind is not marked
line by line, and the summary above restates marked statements from below.

- **[M]** measured on this host on 2026-12-02 (the host is described under
  [What was measured](#what-was-measured-on-this-host)).
- **[A*n*]** from Apple's page number *n* in [Sources](#sources), read on 2026-12-02 and
  paraphrased.
- **[U]** unknown: not stated on a page that was read, or not exercised.
- **[R]** from this repository's own documents, named where used.
- *Reading:* a conclusion drawn here from the marked statements. Apple has not said it.

### Result for each deployment

| Deployment | Result | The caller Apple supports | What stands in the way | Whose quota on a shared install |
| --- | --- | --- | --- | --- |
| **The Developer ID Mac app**, calling PCC through the FoundationModels framework in the app | **Unsupported as documented** | An app carrying `com.apple.developer.private-cloud-compute` [A4][A5], from a developer who meets the three eligibility criteria, distributed on the App Store, with TestFlight and ad hoc distribution for testing [A1] | `LoonInspect.app` is Developer ID signed with no entitlements and is not on the App Store [R: `macos-app.md`]. Developer ID is not named on [A1], and PCC is not on the macOS capability list at all [A11]. Whether Apple grants the entitlement for Developer ID distribution: [U] | The person using that Mac. Apple describes a per-user budget [A2] and a daily limit kept per device and per feature category [A17] |
| **Docker, or the Mac app's backend, calling `fm serve` with the model `pcc`** on a Mac | **Unknown** as a supported path. It is personal development access at most | Apple's own `fm` binary, running as the signed-in person, under the CLI's licence [M] | The CLI licence allows programmatic use of Apple's models only as expressly permitted [M], and Apple did not answer the direct question in public [A16]. `fm` refuses PCC outside the Terminal app [M] and has a message requiring an iCloud account [M, read from the binary]. No inference verified [U] | The Mac user whose session runs `fm serve`. *Reading:* every operator's click would spend that one person's device allowance |
| **A headless server** (a Linux container host, an AWS or hosted pod) | **Unsupported** | None. A PCC request starts on a person's Apple device, which authenticates and validates the node [A6][A7]; the API exists only on Apple's operating systems at version 27 [A2]; Apple describes no API key or server credential [A3] | There is no Apple device to make the request. A Mac with nobody at it is the row above plus the Terminal requirement: `fm` refused PCC in a session not started from Terminal [M]. SSH and launchd were not exercised [U] | Not applicable |

**Development access is not a distribution path.** Two kinds of development access exist:

- *The CLI.* `fm respond --model pcc` and `fm serve` on the developer's own Mac. Apple presents the
  `fm` tool for scripting, automating model workflows and prototyping without app code [A15]. The
  caller needs no entitlement of its own, because the caller is Apple's binary [M].
- *An entitled build.* Once Apple assigns the entitlement to the account, the developer can build
  with it and test through TestFlight or ad hoc distribution [A1]. How "ad hoc" applies to a Mac
  app is [U].

The one distribution path [A1] names is the App Store. *Reading:* neither kind of development
access lets LoonInspect ship PCC to a customer, and the `fm serve` route would make each customer's
own CLI licence and personal allowance carry a product feature.

### Question 1: eligibility, acceptable use and restrictions

**Eligibility** [A1]. A developer qualifies who is enrolled in the App Store Small Business
Program, has fewer than 2 million first-time App Store downloads across their apps, and has the PCC
entitlement assigned to their account. Access carries no cloud API cost. A developer who passes
the download threshold or leaves the program is notified and has six months to move to something
else. PCC is offered where Apple Intelligence is available.

- The Small Business Program is for developers with no more than USD 1 million in App Store
  proceeds; the Account Holder enrols and accepts the Paid Apps agreement [A12].
- The entitlement is managed: Apple assigns it to the account on request, the Account Holder
  submits the request, and it then travels in the app's provisioning profile [A9][A10]. Some
  managed entitlements are assigned for only some distribution types [A10]. Which types PCC is
  assigned for is [U].
- The request form is behind a sign-in and was not read [U].
- Whether the LoonSec account is in the Small Business Program, or has any App Store app, is [U]
  and is the account owner's to answer.

**What the native API requires** [A4]. Creating the model object starts an authentication and
readiness check with the system and the server. Without the entitlement, authentication fails
with a logged warning, the availability check can still read as available, and the app stops with
a fatal error on its first prompt.

**The `fm` route.** `/usr/bin/fm` is an Apple platform binary (identifier `com.apple.fm`, no team).
Its entitlements include Apple Account access and model-manager inference, and do not include
`com.apple.developer.private-cloud-compute` [M]. Its licence (`fm license --show`, FM1 version
1.1) binds the user to the macOS licence and to a promise not to programmatically access or use
Apple's models through Apple software or services "except as expressly permitted" [M]. A developer
asked Apple in August 2026 whether a distributed Mac app may use `fm serve`, PCC included. The
Apple staff reply pointed to the Developer Program License Agreement and the PCC eligibility
requirements, and said neither yes nor no [A16]. *Reading:* Apple treats app access to PCC as the
entitlement's business, and has not expressly permitted a product to reach PCC through a user's
`fm serve`.

**Acceptable use.** The Developer Program License Agreement binds anyone using the framework or a
model it reaches to the Foundation Models acceptable-use requirements, with reasonable guardrails
[A14]. Those requirements are a list of prohibited uses [A13]. None names device management, IT
administration or security tooling. The nearest are: violating another's privacy rights; deciding
without human supervision in high-risk domains, employment among them; and classifying people by
behaviour in a way that leads to unfavourable treatment. The Apple Intelligence Usage Terms add
that excessive or automated use may be throttled or suspended [A18].

*Reading:* Explain is not a prohibited use. It answers one click from a person, shows the facts
code selected before any model text, takes no action, and keeps personal values out of the model's
copy [R: `ai-layer.md`, `ai-threat-model.md`]. Apple has not confirmed that reading [U]. The
acceptable-use page does not say whether it covers PCC or only the on-device model [U].

**Session, account and organisation.**

- `fm` refused PCC in a session that was not started from the Terminal app, and its message says
  to use Terminal [M]. Which callers it trusts is not documented on any page read [U].
- The binary carries a message that PCC requires an iCloud account [M, read from the binary]; the
  issue records that message on a macOS 27.3 test host.
- The `fm` licence has to be accepted before use, in a terminal (the binary's own message names
  `sudo fm license`); this Mac had already accepted it [M].
- Managed Apple Accounts, organisation-owned Macs and supervision are not mentioned on any PCC page
  read [U]. The MDM Restrictions payload and the Apple Intelligence settings declaration, as read
  today, have no key that names PCC [A19]. What a Mac shows when its organisation restricts Apple
  Intelligence's server features is [U].
- Apple's security guide says a request may be served by an Apple silicon node or a Google Cloud
  node, validated the same way [A6][A7]. That belongs in any disclosure.

**Quota.** Apple describes the quota as a per-user request budget [A2] and as the allowance of the
person running the app [A4]. Each device has its own daily limit per feature category, and
third-party apps using Apple's models in PCC are one category [A17]. Limits reset daily, around
midnight in the device's time zone [A17]. A paid iCloud+ plan of 200 GB or more raises the limit
(up to 2, 5, 10 and 20 times for the four tiers), shared across the Apple Account's devices and
family; that increase starts with the 27.3 release and, for some features, is not offered in the
EU, the UK, China, Brazil or South Korea [A17]. No page read gives a number for the standard limit
[U]. Apple's access page adds that expanded access to these features will be offered for a fee in
the future, with no date or terms [A1]. Which category a request made through `fm` is counted in is [U].

### Question 2: what setup can verify before sending data

All of this section's "over HTTP" column is [M]: `fm serve` was started on a free loopback port,
read with `GET` only, and stopped. The native column is read from the SDK's interface file [M] and
Apple's reference [A2][A4]. No prompt was sent to any model.

| Signal | Native API, in an entitled app | `fm serve` over HTTP |
| --- | --- | --- |
| The model is listed | not applicable | `GET /v1/models` listed `pcc` while it was unavailable. The entry has `id`, `object`, `owned_by` and `created`, nothing else |
| The model is available | `availability` and `isAvailable`; the reasons are `deviceNotEligible` and `systemNotReady`. Available does not prove the app is authorised [A4] | `GET /health` gives each model `available` and, when false, a `reason` sentence |
| Context size | `contextSize`, read at run time. Apple documents 32K tokens for the cloud model [A3] | Not reported by either endpoint. `fm count-tokens` works with the on-device model only |
| Quota and reset | `quotaUsage`: below the limit (with an approaching flag) or reached, an optional `resetDate`, and a system sheet for upgrading. The reset date is empty when unknown or when usage is well below the limit [A3] | No endpoint (`GET /v1/quota` answered 404). `fm quota-usage` exists on the command line only |
| Attestation, or other evidence of where it ran | No symbol for it in the interface | None in either endpoint, and no such term in the binary's strings |

So through `fm serve`, setup can verify **availability and its reason, from `/health`**, and
nothing else. A model listing is not availability: today `pcc` was listed and unavailable in the
same minute. Context size, quota, reset time and attestation do not reach the backend before a
request. The binary's strings include `insufficient_quota`, `limit_reached`, `approaching_limit`
and `resets_at`, which suggests quota appears in a reply or an error; that was not exercised [U].

The Mac validates the PCC node's attestation itself, before releasing the request's key [A7]. The
person at that Mac can turn on the Apple Intelligence Report in Privacy & Security settings and
export the attestation bundles of the nodes their device used [A8]. *Reading:* that is the only
evidence of execution Apple documents, it stays on the Mac, and a LoonInspect backend cannot read
it.

**Failure states.**

| State | What was seen or read | Status |
| --- | --- | --- |
| `fm` started outside the Terminal app | `Private Cloud Compute is not available in this context. Please use the Terminal app.` from `fm models` and `fm quota-usage` (both exit 1) and as the `/health` reason | measured |
| Signed out of iCloud | `Using Private Cloud Compute requires an iCloud account.`, followed by an instruction to sign in in System Settings | read from the binary; not reproduced today. The Terminal refusal came first, so this session cannot say whether this Mac is signed in |
| Offline | The native errors are a network failure and a service-unavailable case [A2]; the binary has `service_unavailable` | not exercised: no network setting was changed |
| Restricted by an organisation | Nothing found | unknown |
| Quota reached | `The Private Cloud Compute usage quota has been reached.`, with the codes `insufficient_quota` and `rate_limit_exceeded`; natively `quotaLimitReached`, with a reset date when known [A3] | read from the binary; not exercised |
| Mac not eligible, or system not ready | `This device does not support Apple Intelligence.` and `The system is not ready. Try again later.` | read from the binary; not exercised |
| Licence not accepted | A message that no terminal is attached and the agreement cannot be shown | read from the binary; this Mac had already accepted |

**A synthetic prompt was not sent.** `fm models` showed `pcc` unavailable in this session, so the
model's reply, its latency and any evidence of execution are unverified, as the issue allows.

### What was measured on this host

All [M], 2026-12-02. Read-only: no setting was changed, no account was touched, and the only
process started was `fm serve` on `127.0.0.1:19761`, stopped after five `GET` requests.

- **Host.** macOS 27.3, Apple silicon. Xcode 27.2, macOS SDK 27.2. The shell was a desktop app's
  child process, not the Terminal app (`TERM_PROGRAM` unset).
- **A pre-release build.** The licence installed with this build is Apple's pre-release seed
  licence: evaluation and development only, with a confidentiality clause. That licence does not
  mention Apple Intelligence or Foundation Models. The released 27.3 may behave differently, and
  the release macOS licence was not read [U].
- **`fm`.** `/usr/bin/fm`, signed 2026-11-18. Commands: `chat`, `config`, `count-tokens`,
  `license`, `models`, `quota-usage`, `respond`, `schema`, `serve`. It names two built-in models:
  `system`, on-device, and `pcc`, on Private Cloud Compute.
- **`fm models`** (exit 1): `system (AFM 3 Core Advanced)` available; `pcc` unavailable with the
  Terminal sentence above.
- **`fm quota-usage`** (exit 1): `System: Not applicable (quota only applies to PCC)`; `PCC:
  unavailable`, with the same sentence.
- **`fm serve`.** Three endpoints by its own help: `GET /health`, `GET /v1/models`, `POST
  /v1/chat/completions`. It reported itself as loopback-only. `/health` answered
  `{"name":"pcc","reason":"…","available":false}` beside `{"name":"system","available":true}`.
- **The SDK.** `FoundationModels` interface, module version 2.1.14, built for macOS 27.2.
  `PrivateCloudComputeLanguageModel` and every member named in question 2 are annotated
  `@available(iOS 27.0, macOS 27.0, visionOS 27.0, watchOS 27.0, *)` and unavailable on tvOS. Its
  errors are `networkFailure`, `quotaLimitReached` (with `resetDate` and an upgrade suggestion) and
  `serviceUnavailable`.

Earlier measurements this one agrees with [R: `ai-layer.md`]: on 2026-09-05, PCC was unavailable
when `fm serve` was started outside the Terminal app; the issue records that Terminal and
background launches gave different results.

### Question 3: what an admin and an operator would see

A sketch, in words, of the least that would have to be true. It is not a proposal to build.

**The admin.** PCC is its own destination in Settings › AI, named *Apple Private Cloud Compute
(Apple's servers)*. It is never a model choice on the Apple card, which keeps meaning the
on-device `system` model and keeps refusing any other [R: `ai-layer.md` ruling 14]. Choosing it is
an explicit cloud opt-in with its own acknowledgement, on top of the AI flag and the AI inference
consent that every off-pod call already needs [R: `data-sharing.md`]. The acknowledgement says
what leaves and to whom: the eligible Explain fields, to Apple's Private Cloud Compute, by way of
`fm serve` on a named Mac, served by Apple silicon or Google Cloud nodes [A6], counted against the
daily allowance of the person signed in on that Mac. The address being a Mac's loopback proves
nothing about where the model runs; the destination is classed as cloud because of the model
asked for. Setup reads `/health` and shows the Mac's own reason sentence when PCC is unavailable.
It does not treat the model listing as readiness, and it says that context size and quota cannot
be checked in advance.

**The share log.** The row already carries what is needed: tier `ai`, the endpoint's origin, the
feature `explain`, the field names and the model asked for [R: `data-sharing.md`, #739]. With
`model: pcc` the page words the row as sent to Apple Private Cloud Compute through that Mac, never
as sent to the Mac.

**The operator.** Explain shows the facts first, as now, with AI off or failing [R: `ai-layer.md`].
The disclosure beside the answer names Apple Private Cloud Compute and the fields actually sent.
When PCC is unavailable the facts stay, and the panel gives a reason the page words and the next
check: `fm serve` not started from Terminal, the Mac signed out of iCloud, the daily allowance
used up (with the reset time if one was given), or the Mac unreachable. It never falls back to
`system` or to another provider on its own; the rule that a refused Apple model is never quietly
sent as `system` applies in both directions [R: `ai-layer.md` ruling 14].

**The payload.** Only the fields Explain already declares as eligible for the model's copy, after
the same omissions and budget [R: `ai-layer.md`]. Personal values stay in the reader's copy. An
extension attribute's script body stays out: #960 ruling 9 allows it only with verified on-device
execution, and PCC is not on the device.

### Open questions

**For the account owner.**

1. Is the LoonSec developer account enrolled in the App Store Small Business Program, and does it
   have any app on the App Store?
2. Is an App Store build of the Mac app ever in scope? Whether the app as built could be one was
   not examined.
3. What does the entitlement request form ask? It needs the Account Holder's sign-in.

**For Apple.**

1. Is `com.apple.developer.private-cloud-compute` granted to a Developer ID–distributed Mac app,
   or only to App Store apps?
2. Is a product calling `fm serve` on the user's own Mac, with the model `pcc`, an expressly
   permitted programmatic use? The public thread [A16] is unanswered on this.
3. Which launch contexts does `fm` trust for PCC, and is refusing SSH, launchd and other apps
   intended?
4. Whose allowance does a request through `fm` draw on, in which category, and what is the
   standard daily limit?
5. Does PCC work under a Managed Apple Account or on a supervised Mac, and which management
   setting governs it?
6. Do the acceptable-use requirements cover PCC, and is explaining fleet inventory to an
   administrator within them?

### Not verified

- A PCC inference, by any route: reply, latency, quota spent, evidence of execution.
- `fm models` from the Terminal app today, and so whether this Mac is signed in to iCloud.
- `fm serve` started over SSH or by launchd.
- The offline, restricted and quota-reached states. The sentences in the table are the binary's
  strings, not observed behaviour.
- Whether a chat-completions reply or error from `fm serve` carries quota or context data.
- The entitlement request form, the document [A1] calls the Apple Intelligence Terms and
  Conditions (the Usage Terms [A18] may be it), and the release macOS 27 licence.
- The released macOS 27.3. Everything measured is from a pre-release build.

### Recommendation

**Defer.** Do not add PCC as a provider or a card. *Reading*, from the sections above:

- The supported path needs an App Store app, Small Business Program enrolment and a managed
  entitlement. LoonInspect ships a Developer ID app and containers.
- The path that technically exists borrows a person's CLI, under a licence Apple has not said
  covers it, in a Terminal session that must stay open, on that person's daily allowance.
- Through that path the backend can verify availability and nothing else, so the budget, the
  quota and the place of execution would all be taken on trust.
- Nothing has shown a PCC inference working for this use.

Reopen it if Apple answers question 1 or 2 with a yes, if an App Store build of the Mac app is
selected for other reasons, or if Apple publishes a paid developer tier with its own terms.

### Decisions that are the maintainer's

1. Whether to ask Apple at all, and by which door: the entitlement request, a support incident, or
   the public thread. Only the Account Holder can file the request [A9].
2. Whether the hand-configured route should stay open. An OpenAI-compatible card can already be
   pointed at `fm serve` with the model `pcc`. The share log names the model, and nothing in
   `backend/app` refuses it by name, as read at `0aeb5ac0` [R: `ai-layer.md` ruling 14, #739].
   This finding does not change that.
3. Whether observations from a pre-release macOS build may be published as they stand. Decided
   for this document on 2026-12-03: the maintainer approved publishing it. The host is named
   by its version only, as elsewhere in this repository.

### Sources

Read on 2026-12-02. *Text* means the page's own text or data file was read directly. *Summary*
means it was read through a summarising fetch, which can drop detail.

| # | Page | Read as |
| --- | --- | --- |
| A1 | [Accessing Private Cloud Compute](https://developer.apple.com/private-cloud-compute/) | text |
| A2 | [PrivateCloudComputeLanguageModel](https://developer.apple.com/documentation/foundationmodels/privatecloudcomputelanguagemodel), with its availability, quota, context-size and error pages | text (the page's data file) |
| A3 | [Adding server-side intelligence with Private Cloud Compute](https://developer.apple.com/documentation/foundationmodels/adding-server-side-intelligence-with-private-cloud-compute) | text |
| A4 | [Detecting available Apple Foundation Models](https://developer.apple.com/documentation/foundationmodels/detecting-available-apple-foundation-models) | text |
| A5 | [com.apple.developer.private-cloud-compute](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.developer.private-cloud-compute) | text |
| A6 | [Anonymous Request Routing](https://security.apple.com/documentation/private-cloud-compute/requestflow) | text |
| A7 | [Attested Request Handling](https://security.apple.com/documentation/private-cloud-compute/requesthandling), node validation | text |
| A8 | [Appendix: Apple Intelligence Report](https://security.apple.com/documentation/private-cloud-compute/appendix_appleintelligencereport) | text |
| A9 | [Capability requests](https://developer.apple.com/help/account/capabilities/capability-requests) | summary |
| A10 | [Provisioning with capabilities](https://developer.apple.com/help/account/reference/provisioning-with-managed-capabilities) | summary |
| A11 | [Supported capabilities (macOS)](https://developer.apple.com/help/account/reference/supported-capabilities-macos) | text, searched for PCC |
| A12 | [App Store Small Business Program](https://developer.apple.com/app-store/small-business-program/) | summary |
| A13 | [Acceptable use requirements for the Foundation Models framework](https://developer.apple.com/support/terms/acceptable-use-requirements-for-the-foundation-models-framework/) | text |
| A14 | [Apple Developer Program License Agreement](https://developer.apple.com/support/terms/apple-developer-program-license-agreement/), §3.3.11 A | text |
| A15 | [Foundation Models framework](https://developer.apple.com/foundation-models-framework/) | summary |
| A16 | [Forum thread 842813](https://developer.apple.com/forums/thread/842813), on programmatic use of `fm serve` | summary |
| A17 | [Learn about iCloud+ with Apple Intelligence and Siri AI](https://support.apple.com/en-us/127901), published 2026-11-16 | summary, two points re-read |
| A18 | [Apple Intelligence Usage Terms](https://support.apple.com/en-us/148587), published 2026-09-09 | summary |
| A19 | [Restrictions](https://developer.apple.com/documentation/devicemanagement/restrictions) and [IntelligenceSettings](https://developer.apple.com/documentation/devicemanagement/intelligencesettings) | text, searched for PCC |

Not readable: the [entitlement request form](https://developer.apple.com/contact/request/private-cloud-compute/)
redirects to a sign-in.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="frontend/public/brand/loon-mark-reversed.svg">
    <img src="frontend/public/brand/loon-mark.svg" alt="The LoonInspect loon" width="120">
  </picture>
</p>

# LoonInspect

**Know what changed on every Mac you manage.**

An inventory record answers one question well: what is on this Mac? The harder questions come later. What changed? When?
What did it say before?

LoonInspect is built to answer those from a record instead of from memory. It reads the inventory you already collect in
Jamf Pro, works out what changed since the last read, keeps the history, and sends each change to your SIEM as its own
event. It installs nothing on the Macs it reports on, it is free, and you run it yourself.

```mermaid
flowchart LR
  J["Jamf Pro"] -- "inventory, read-only" --> L["LoonInspect<br/>What changed?"]
  L -- "each change, as an event" --> S["Your SIEM or webhook"]
  L -- "every reading" --> H["A history you keep"]
```

This is one change, shortened, from a made-up Mac:

```json
{
  "event": "device.change",
  "deviceMeta": { "hostName": "DESIGN-014", "trigger": "sweep", "shortDate": "2026-12-14" },
  "section": "applications",
  "entryIdentity": { "name": "Example.app", "bundleId": "com.example.app" },
  "change": "updated",
  "old": { "version": "7.1.9" },
  "new": { "version": "7.2.2" }
}
```

## What you get

- **Changes you can search.** Apps, macOS, security settings, groups, profiles, certificates, local accounts and extension
  attributes. A read that finds nothing new sends no change events.
- **A history that stays.** LoonInspect keeps what each Mac looked like each time it was read. A Mac you remove from Jamf
  Pro keeps its history here.
- **Your tools, not ours.** Events go to Splunk, Elastic, RunReveal or any webhook, and a failed delivery is tried again.
  Each destination takes only the event types you pick, from changes alone to a full snapshot of every Mac.
- **Vulnerability answers for the exact build installed**, including a plain "we did not look at this one".
- **Help deciding what to patch first.** Compare patch deadlines, save a patch plan, and hand an auditor a dated report.
- **AI only if you want it.** Every AI feature is off until an administrator turns it on, including the built-in server that
  connects Codex or Claude.

## Quick start

There are two ways to run it. Both hold the same product.

| | Mac app | Container |
| --- | --- | --- |
| **Best for** | A first look at your own fleet, from your own Mac | Watching a fleet every day |
| **Runs** | While it is open and the Mac is awake | All the time |
| **Needs** | Apple silicon, macOS 26 or 27 | Docker with Compose |

**The Mac app.** Download the disk image from the [latest release](https://github.com/LoonSecIO/LoonInspect/releases/latest),
drag LoonInspect to Applications and open it. Then do step 3 below. The [Mac app guide](docs/macos-app.md) has the rest.

**The container.** Five steps:

**1. Get the newest release.**

```bash
git clone https://github.com/LoonSecIO/LoonInspect.git
cd LoonInspect
git checkout "$(git tag --list 'v*' --sort=-v:refname | grep -v -- -rc | head -1)"
```

**2. Make your secrets.** They go in `.env`, which stays on your host. Keep a copy somewhere safe: a backup restored without
its `ENCRYPTION_KEY` cannot read your saved connections.

```bash
cp backend/.env.example .env
{
  echo "ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')"
  echo "POSTGRES_PASSWORD=$(openssl rand -hex 32)"
  echo "POSTGRES_APP_PASSWORD=$(openssl rand -hex 32)"
} >> .env
```

**3. Create the Jamf Pro API Role and client.** In Jamf Pro, open **Settings → System → API roles and clients**. Every
privilege LoonInspect asks for is a read. `Read Computers` is the one it cannot work without, and
[six more](docs/install.md#3-create-the-jamf-pro-api-role-and-client) fill in groups, departments and the rest.

**4. Build and run.**

```bash
GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build
docker compose logs app | grep "claim token"
```

**5. Open <http://localhost:8001>.** Paste the claim token, create your account, then connect Jamf Pro and add a destination.

If the connection tests green and the first read finds no Macs, check the API Role: the test checks sign-in only. For
anything else, start with [troubleshooting](docs/troubleshooting.md). The [install guide](docs/install.md) covers every step
in full, along with prebuilt images, your own PostgreSQL, Splunk, and Jamf Pro webhooks.

## Vulnerability answers, including "we don't know"

LoonInspect answers for the build that is actually on the Mac. The answer is always one of these:

| You see | It means |
| --- | --- |
| **Findings** | This build was checked. You get the count, the severity bands, the CVE ids, and which are on CISA's KEV list. |
| **No findings** | This build was checked, and nothing was found. |
| **Outside the corpus** | Nobody looked at this build. It is shown in amber, never as a zero. |
| **Not assessed** | No vulnerability data is answering for your organization. |

The data comes from LoonVD, which LoonSec compiles daily from public sources that include NVD and CISA's KEV list. On
21 December 2026 it covered about 32,000 builds across about 660 titles, so expect some of your apps to read *Outside the
corpus*. LoonVD is built outside this repository and is not open source.

It comes to instances that take part in community sharing, described next. The lookup happens on your side, so no question
about a Mac leaves to get an answer. [How it works, and what it will not claim](docs/vulnerabilities.md).

*This product uses the NVD API but is not endorsed or certified by the NVD.*

## What leaves your network

You should not have to read source code to learn this.

| Goes to | What is sent | When |
| --- | --- | --- |
| **Your Jamf Pro** | Requests to read inventory | Once you connect it |
| **Your destinations** | Your events | Once you add one |
| **Jamf's public patch catalog** | Requests for the list of titles and versions | On a schedule, once you connect Jamf Pro |
| **LoonSec, update check** | [Five keys](docs/update-check.md) about this install, none about your fleet. LoonSec counts the check and gets no identifier. | Daily, on by default. `UPDATE_CHECK=false` stops it. |
| **LoonSec, community sharing** | [Hashed app and OS keys with counts](docs/data-sharing.md), under a random ID. The counts add up to your fleet's size. No device rows, serials, hostnames or user names. | Daily, if you say yes. Setup asks with the box already ticked, so untick it to decline. |
| **GitHub** | Requests for Fleet's public app catalog, which say nothing about you | Off by default |
| **An AI provider you choose** | What that feature needs, listed in a log you can read | Off by default |

Two more requests happen only when a person asks: refreshing the macOS release feed, and **Check for Updates…** in the
Mac app.

## What it does not do

- **It reads Macs from Jamf Pro, and nothing else.** iPhones, iPads and other device management tools
  [are not covered](docs/mobile-devices.md).
- **It changes nothing in Jamf Pro or on a Mac.** It will not deploy a patch for you.
- **It is not a scanner, and it scores nothing itself.** It reports what the published data says about the build Jamf Pro
  reported. There is no EPSS.
- **There is no SSO or SCIM yet.** People sign in with a password, plus an authenticator code or a passkey.
- **It sends no email.** An administrator sets each new account's first password.

Some things are [ruled out for good](docs/v-never.md), with the reasons written down. The limits we have measured, such as
how fast the database grows, are in [Known issues](KNOWN_ISSUES.md). Read that before you size a disk.

## Go deeper

Start with the question you have.

| Question | Where to look |
| --- | --- |
| How does the whole thing work? | [Architecture](docs/ARCHITECTURE.md), which opens with a short explanation and a diagram |
| How do I send events to Splunk? | [Splunk setup](docs/splunk-setup.md), and [every field on the wire](docs/splunk-wire-vocabulary.md) |
| Can Jamf Pro tell it the moment a Mac changes? | [Jamf Pro webhooks](docs/jamf-webhooks.md) |
| Is everything encrypted? | Saved credentials are, with Fernet. [HTTPS is yours to turn on](docs/network-security.md), and that page also covers *Behind a reverse proxy* and *Response headers*. |
| How do I back it up and restore it? | [Operations](docs/operations.md), where every command was run before it was written down |
| Upgrading an existing install | [Install guide](docs/install.md#upgrading-an-existing-install). Back up first. |
| Which build am I running? | [Install guide](docs/install.md#which-build-am-i-running) |
| Accounts and roles | [Four roles, passkeys and password resets](docs/install.md#accounts-and-roles) |
| How are organizations kept apart? | By PostgreSQL's own row-level security. The app connects as [a role that cannot bypass it](docs/install.md#2-configure-environment-variables). |
| Update notifications | [The whole request, and how to stop it](docs/update-check.md) |
| Community data sharing | [What is shared, and what never is](docs/data-sharing.md) |
| Connect Codex or Claude | [The MCP guide](docs/mcp.md) |
| Everything else | [The index of every document](docs/README.md) |

<details>
<summary><strong>What is deleted, and when</strong></summary>

**No fleet data here is deleted unless you say so.** Devices, installed apps, extension attributes and the record of each
reading have no retention setting and no purge job. The change log is kept for ever by default too, and it is the one record
with a clock you can set: `CHANGE_LOG_RETENTION_DAYS` bounds it to that many days, and `0`, the default, leaves every row.

What this project prunes on its own is the machinery around that record, never the record: the delivery outbox (7 days, or 30
for an event whose delivery dead-lettered), finished runs and the closed alert latches that go with them (30 days), the
audit log (30 days), the share log of what left the box for community sharing or AI (90 days), terminal inventory
summary jobs and cached prose (8 days), summary metric counters (25 hours), AI usage aggregates and lifecycle metadata
(90 days), the URL, text and contact written on a coverage request or match report (90 days after its case closes),
each question asked of the agent with its answer and the tool calls behind it (30 days), a standing order an
administrator stopped or that expired, with its findings (30 days after), expired or revoked sessions (a day after they
die), and the passkey challenges nobody answered (five minutes). The change log joins that list only if you set its clock.
[Known issues](KNOWN_ISSUES.md) says what keeping everything means at scale.

</details>

## Get help, or help out

- **Found a bug, or have an idea?** [Open an issue](https://github.com/LoonSecIO/LoonInspect/issues/new/choose). Include the
  build string from **Settings → Support**.
- **Want to talk it through?** Find us in `#loonsecio` on the [MacAdmins Slack](https://macadmins.org/). Nobody is on call.
- **Found a security problem?** Keep it out of public issues. Use **Security → Report a vulnerability** on this repository, or
  email **security@loonsec.io**. [SECURITY.md](SECURITY.md) has the details.
- **Want to contribute?** Start with [CONTRIBUTING.md](CONTRIBUTING.md), and open an issue before a large change.

Screenshots of LoonInspect are mostly hostnames and serial numbers. Black those out before you post one.

More about the project is at [loonsec.io](https://loonsec.io).

## License

Apache-2.0. The full text is in [LICENSE](LICENSE).

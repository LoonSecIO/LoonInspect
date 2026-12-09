# Pointing Jamf Pro's webhooks at LoonInspect

Status: **built**, 2026-09-12 ([#406](https://github.com/LoonSecIO/LoonInspect/issues/406)) ·
What LoonInspect does is read out of the code — the receiver in `backend/app/api/webhooks.py`,
the fetch in `backend/app/mdm/service.py` (`ingest_webhook`), and the panel in
`frontend/src/features/mdm/WebhookSetupPanel.tsx`. What Jamf Pro does is Jamf's, and says so:
its form is taken from Jamf's documentation
([Webhooks](https://docs.jamf.com/10.34.0/jamf-pro/documentation/Webhooks.html)), and its
labels move between versions, so check them against your own Jamf Pro as you go.

Webhooks are the real-time half. The scheduled device sweep still reads every Mac on its
schedule; a webhook reads one Mac the moment Jamf Pro says it changed, so what an operator
sees between sweeps is current. Skip this whole document and LoonInspect still works — it
is only ever as fresh as the last sweep.

One webhook is one HTTPS `POST` from Jamf Pro to `/webhooks/jamf/<connection id>`, carrying
the header `X-API-Key: <secret>` and a JSON body naming an event and a computer. LoonInspect
checks the secret before it reads the body, reads the event name and the computer's Jamf
id, then **fetches** that computer's inventory from Jamf Pro — a computer webhook carries
no application list — and answers once the reading is written. Two events do that:
`ComputerInventoryCompleted` and `ComputerAdded` (`REACTIVE_WEBHOOK_EVENTS` in
`backend/app/mdm/jamf/client.py`). Every other event is answered `200 ignored`, named in an
info line in the container log, and costs no API call and no run (#76).

## 1. Before you start: can Jamf Pro reach it?

Jamf Pro calls LoonInspect, never the other way round, so the question is whether *Jamf
Pro* can open the address, not whether you can.

- **Jamf Cloud calls from the internet.** LoonInspect needs a name (or address) and a port
  that the internet can reach. A laptop, `localhost`, a private address or a name only your
  network resolves will not work, and the setup panel says so when it sees one. An
  on-premises Jamf Pro can call a private address on its own network.
- **A firewall or security group in front of LoonInspect must admit Jamf.** Jamf publishes
  the addresses Jamf Cloud calls out from in
  [Permitting Inbound/Outbound Traffic with Jamf Cloud](https://docs.jamf.com/technical-articles/Permitting_InboundOutbound_Traffic_with_Jamf_Cloud.html).
  Admit those on LoonInspect's port and nothing else changes.
- **HTTPS, always.** Jamf Pro does not sign its webhooks, so the header is the whole
  authentication, and anyone who reads one callback can replay it
  ([auth-design.md](auth-design.md) §4.7). Over plain `http` it crosses the network
  readable; the panel warns when the address is `http`.
- **The certificate.** Whether Jamf Pro accepts a certificate it does not trust — the
  self-signed one a fresh LoonInspect serves — was **not** tested for this guide. Use a
  certificate from a public CA where you can. If webhooks never arrive at all
  ([troubleshooting.md](troubleshooting.md) §7, step 1), the certificate is the next thing
  to rule out after reachability.

## 2. In LoonInspect: Set up

**Settings › Connections.** Below the connections table, each Jamf Pro connection has its
**Collections**, and one of them is named **Webhook** — every Jamf connection is created
with it. Click **Set up** on that row.

1. **Turn on.** Receiving starts off, and a connection that is not receiving refuses every
   webhook. Turning it on without a secret makes one in the same save, and shows its
   header once.
2. **Copy the address** (panel item 1). It is the address your browser reached LoonInspect
   by, plus `/webhooks/jamf/<id>`. If you opened LoonInspect by a name Jamf Pro cannot use,
   the panel says so: open it by the name Jamf Pro will use, and the address follows.
3. **Copy the header** (panel item 2), now. It reads `{"X-API-Key":"…"}` — a JSON object,
   because that is what Jamf Pro's Header Authentication takes. LoonInspect shows it
   **once**: it is stored encrypted, and no page and no API response returns it again. If
   you lose it, Rotate (§6).

The secret is 32 random bytes made in your browser. If you would rather use your own,
**Use a secret of my own** takes one and shows its header once in the same way; a generated
one is stronger than anything typed. Basic authentication with the secret as the password
also works on the receiving side, but Header Authentication is what the panel hands you,
and what this guide sets up.

## 3. In Jamf Pro: the first webhook

**Settings › Global › Webhooks › New.** (Jamf's documentation calls the section *Global
Management*.)

| Field | Value |
| --- | --- |
| Display Name | anything, e.g. `LoonInspect — inventory completed` |
| Webhook URL | the address from Set up |
| Authentication Type | **Header Authentication** |
| Header Authentication | the header from Set up, pasted exactly as it is shown |
| Connection Timeout | 5 seconds |
| Read Timeout | **5 seconds or more** — see below |
| Content Type | **JSON** |
| Webhook Event | `ComputerInventoryCompleted` |

**Save.**

- **The header is pasted as-is.** Jamf takes key-value pairs in JSON, so
  `{"X-API-Key":"…"}` is the whole of it — not wrapped in another object, and not
  `X-API-Key: …` on one line. Jamf refuses a few header names inside that object
  (`Content-Type`, `User-Agent`, `Accept-Encoding`, `Content-Length`, `Host`); `X-API-Key`
  is not one of them. A header that does not reach LoonInspect is logged as `no_header`
  ([troubleshooting.md](troubleshooting.md) §7).
- **JSON, not XML.** LoonInspect reads JSON only. An XML webhook is refused with a `422`
  and a log line naming this setting.
- **Why the read timeout.** LoonInspect answers once it has read the Mac from Jamf Pro and
  written the reading. Measured 2026-09-12 against a Jamf Cloud instance, with webhooks naming
  real Macs, that took about one second from arrival to answer (0.98 and 1.01 seconds), reads
  and writes together. Jamf's own API example sets a 2-second read timeout, which leaves
  little room on a busy instance or a Mac with a large inventory. Five seconds is a
  starting configuration, not a response-time guarantee: retries and outages can take
  longer. See §9 before setting a shorter processing budget. The connection timeout
  covers only opening the connection.

## 4. The second webhook: `ComputerAdded`

**New** again, with every field the same except **Webhook Event**: `ComputerAdded`. A
Jamf webhook carries one event, and LoonInspect acts on these two, so it is two webhooks.

Do **not** add `ComputerCheckIn`. A check-in fires every time each Mac checks in, and
LoonInspect drops it on purpose (#76): it would be traffic that reads nothing. Any other
event is dropped the same way and named in the container log.

## 5. See it work

On a test Mac, run `sudo jamf recon`. That submits inventory, and Jamf Pro fires
`ComputerInventoryCompleted`. Within seconds:

- **Set up** shows *Last webhook run* with the time — close the panel and open it again to
  re-read it;
- the Overview's status strip counts it in *+N webhook sweeps since*;
- `GET /api/runs?trigger=webhook&pageSize=5` lists it ([troubleshooting.md](troubleshooting.md)
  §0 shows how to call the API).

Nothing? [troubleshooting.md](troubleshooting.md) §7 walks it from the container log.

## 6. Rotating the secret

**Rotate** on Set up makes a new secret and shows its header once. It is one secret, not
two: the old one stops working the moment you confirm, and every Jamf webhook is refused
until the new header is pasted into it. There is no changeover window
([auth-design.md](auth-design.md) §4.7).

1. **Rotate** in LoonInspect, and copy the new header.
2. In Jamf Pro, open each LoonInspect webhook — both of them — paste the new header into
   Header Authentication, and **Save**.

Webhooks that arrive between the two steps are refused and logged as `wrong_secret`; the
next sweep reads what they would have. Rotate is also the whole answer to a lost header:
LoonInspect cannot show the old one again, so a new one is the only way back.

## 7. Turning it off

**Turn off** on Set up. Every webhook is then refused (logged as `receiving_off`), and the
secret is kept for when you turn it back on. Remove or disable the webhooks in Jamf Pro
too, or Jamf Pro goes on calling an address that refuses it.

Disabling the **Webhook collection** is not the off switch, which is why the row no longer
offers it. The collection decides only what each webhook reads: switch it off and webhooks
keep arriving, and each reads every section instead of the collection's.

## 8. What the Webhook collection controls

**Edit** on the Webhook row sets the sections a webhook reads, and the extension attributes
it leaves out of the hash, exactly as a device sweep's do. A narrower collection makes each
webhook cheaper against Jamf Pro — and makes each webhook's snapshot partial by design:
[splunk-setup.md](splunk-setup.md) §7 says what a section outside the aperture looks like
on the wire.

The sweep keeps its own sections, and the change log does not narrow with the webhook. Each
section is compared with the last read that read it: a webhook that reads only applications
logs application changes, and the next sweep compares security, local accounts, the OS and
the rest with the sweep before it. SIP turned off, a new local admin or a macOS update between
two sweeps is logged by the second sweep whether or not an applications-only webhook came
between them, and the change's window starts at the sweep its old value came from
([change-log.md](change-log.md) §3).

A different quarantine on the Webhook collection and the sweep is a narrower read too: an
extension attribute one of them leaves out is not logged as removed when the webhook skips
it, nor as added when the sweep reads it again. Two limits remain:

- **A change to that extension attribute is not logged** while the two disagree. It is
  compared only between two reads in a row that both admit it, and with a recon webhook
  between every pair of sweeps there are none. Quarantine it on both, or on neither.
- **A section's last read is looked for at most 64 spans back.** A Mac whose narrow reads
  moved that often between two full sweeps has the older sections taken as a first read
  at the next one: a baseline, with no change rows.

## 9. How fast: Sign-in reuse

Most of a webhook's second is spent talking to Jamf Pro: signing in (a TLS handshake and a
token exchange), the aperture's two small reads, and the Mac's inventory. The sign-in is the
part a connection can keep. **Sign-in reuse**, on the connection's form beside Test
connection, says how much it keeps ([#412](https://github.com/LoonSecIO/LoonInspect/issues/412)):

| Mode | What it keeps | A webhook's Jamf work, measured |
| --- | --- | --- |
| **No cache** | Nothing: every run and webhook signs in from scratch. | 924–1123 ms, every time |
| **Cache and hold** *(the default)* | The token and one open connection, while the token lives. | 929 ms for the first; 491–499 ms for the ones that follow it |
| **Perpetual cache** | The same, and it renews the token before it expires. | 589 ms after a renewal; 707 ms after two quiet minutes (token ready, connection reopened) |

Measured 2026-09-12 against a Jamf Cloud tenant from one site: three webhooks per mode, the
Mac's inventory included, LoonInspect's own writes not. Your numbers will differ by distance
and by how busy Jamf is; the proportions will not.

What each costs Jamf is the other half of the choice. A token there lived **179 seconds**,
and LoonInspect replaces one 30 seconds early:

- **No cache** asks for a token per webhook — a thousand Macs submitting inventory in the
  same few minutes are a thousand token requests.
- **Cache and hold** asks for one about every two and a half minutes *while webhooks keep
  arriving*, and none while the fleet is quiet. That is why it is the default.
- **Perpetual cache** asks for one about every two and a half minutes *always* — about 580 a
  day per connection — so that even the first webhook after a quiet spell finds a token
  ready. Choose it when that first webhook matters more than the steady traffic.

The kept connection is closed after two idle minutes, before anything between you and Jamf
is likely to drop it; Jamf Cloud itself kept idle connections open past four minutes in the
same measurement. The token never leaves the running container's memory: it is not stored,
not logged, and gone when the container stops. Changing the connection's address,
credentials, User-Agent override or this setting discards what was kept at once.

Those samples fit within five seconds; they do not bound an outage, retry ladder or
database wait. Configure Jamf's read timeout for the recovery policy you have verified.

LoonInspect acknowledges synchronous ingestion after the inventory transaction commits.
`WEBHOOK_TIMEOUT_SECONDS=0` (default) disables the processing budget. Webhook retries
still have a finite four-second window: a longer Retry-After ends the read immediately
with Jamf's response status. An operator can opt into a pre-commit budget, for example
`4`, after verifying sender redelivery or accepting recovery by Run now / scheduled
sweeps. It includes acquisition, sign-in locking, HTTP waits, backoff and persistence.
A timeout before commit answers `502`, with the run error distinguishing whether any
inventory was read. Once inventory is saved, slow closing bookkeeping still answers
`200` and the run closes succeeded with its real counts.

Recovery reads, terminal run release (UPDATE and commit), and closing events/logs each
have separate one-second limits. Database cancellation and response transport mean this
is not a hard end-to-end guarantee. `Run close bookkeeping timed out` means the durable
verdict stands but a closing event or log may be absent. `The webhook could not close its
run` means to check database connectivity; a row still running can be reclaimed. No
durable webhook receipt queue exists, and Jamf redelivery has not been established by
these tests. A retry remains safe under the ledger's repeat/stale guards.

The authenticated body must arrive within five seconds, even when the processing budget
is off; a slow body gets `408` (check the sender and proxy connection). At most eight
reactive events with a valid computer id are admitted per server worker after authentication
and filtering;
excess work answers `503` with `Retry-After: 1`. Each worker has its own allowance and
pool. Network reads hold no ingest transaction. Writes for one computer serialize, with
a five-second lock-wait limit and an explicit `503` if busy. A credential or endpoint rejection (4xx), or an invalid token body,
shares a sanitized error for five seconds with callers using the same sign-in cache.
Cancellation, transport failures and 5xx replies leave the next caller free to try. Changed credentials reset that cache. Webhooks honor the full numeric or HTTP-date
`Retry-After` only when its delay fits the remaining retry window. Otherwise the read
fails immediately, with the upstream status recorded. A configured budget supplies that
window; without one it is four seconds. Sweeps retain their 30-second cap.

A delivery refused by a busy device/shared write closes its run without a `run.failed`
alarm. Its `503` invites a retry; the delivery already holding the write carries the inventory.
